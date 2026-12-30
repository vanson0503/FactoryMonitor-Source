"""Local desktop actions. Only the workstation configuration supplies executable paths."""
import configparser
import ctypes
import logging
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

import httpx
import psutil

log = logging.getLogger("factorymonitor.automation")

class Windows:
    """Read visible top-level application frames from the desktop accessibility bus."""
    def __init__(self):
        from ctypes import c_char_p, c_int, c_void_p, c_uint
        lib = ctypes.CDLL("libatspi.so.0")
        def bind(name, result, *args):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = result, args
            return fn
        self.desktop = bind("atspi_get_desktop", c_void_p, c_int)
        self.count = bind("atspi_accessible_get_child_count", c_int, c_void_p, c_void_p)
        self.child = bind("atspi_accessible_get_child_at_index", c_void_p, c_void_p, c_int, c_void_p)
        self.pid = bind("atspi_accessible_get_process_id", c_uint, c_void_p, c_void_p)
        self.role = bind("atspi_accessible_get_role_name", c_void_p, c_void_p, c_void_p)
        self.name = bind("atspi_accessible_get_name", c_void_p, c_void_p, c_void_p)
        self.states = bind("atspi_accessible_get_state_set", c_void_p, c_void_p)
        self.has = bind("atspi_state_set_contains", c_int, c_void_p, c_int)
        self.unref = ctypes.CDLL("libgobject-2.0.so.0").g_object_unref
        self.unref.argtypes = [c_void_p]
        self.free = ctypes.CDLL("libglib-2.0.so.0").g_free
        self.free.argtypes = [c_void_p]
        if bind("atspi_init", c_int)() not in (0, 1):
            raise RuntimeError("Không kết nối được dịch vụ trợ năng desktop")

    def text(self, fn, obj):
        pointer = fn(obj, None)
        if not pointer:
            return ""
        try:
            return ctypes.string_at(pointer).decode(errors="replace")
        finally:
            self.free(pointer)

    def children(self, obj):
        for index in range(max(0,self.count(obj,None))):
            child = self.child(obj,index,None)
            if child:
                try:
                    yield child
                finally:
                    self.unref(child)

    def visible(self, pids, title):
        root = self.desktop(0)
        if not root:
            raise RuntimeError("Không đọc được danh sách cửa sổ")
        try:
            for app in self.children(root):
                if self.pid(app,None) not in pids:
                    continue
                for window in self.children(app):
                    if self.text(self.role,window) not in ("frame","window"):
                        continue
                    if title and self.text(self.name,window) != title:
                        continue
                    states = self.states(window)
                    if states:
                        try:
                            if self.has(states,25) and self.has(states,30):  # SHOWING, VISIBLE
                                return True
                        finally:
                            self.unref(states)
            return False
        finally:
            self.unref(root)


def target(value):
    if not value:
        raise ValueError("Thiếu đường dẫn ứng dụng trong apps.conf")
    path = Path(value).expanduser().resolve(strict=True)
    if path.suffix == ".desktop":
        entry = configparser.ConfigParser(interpolation=None)
        entry.read(path, encoding="utf-8")
        words = shlex.split(entry["Desktop Entry"]["Exec"])
        import shutil
        exe = shutil.which(words[0])
        if not exe:
            raise ValueError("Không xác định được Exec trong launcher")
        return ["gio","launch",str(path)], Path(exe).resolve()
    if not path.is_file() or not os.access(path,os.X_OK):
        raise ValueError("Ứng dụng chưa có quyền thực thi")
    return [str(path)], path


def matching(exe):
    result = []
    for proc in psutil.process_iter(["exe","uids"]):
        uid = proc.info["uids"]
        if uid and uid.real == os.getuid() and proc.info["exe"] == str(exe):
            result.append(proc)
    return result


def execute(action, report, windows):
    if os.geteuid() == 0:
        raise ValueError("Tác vụ cần chạy trong phiên desktop người dùng")
    cfg = None
    if isinstance(action,str):
        launcher = {"restart":"MAIN_APP","update":"UPDATE_APP"}[action]
        action = [dict(op="close",app="MAIN_APP"),dict(op="open",app=launcher),dict(op="wait",app="MAIN_APP")]
    if not 1 <= len(action) <= 32 or action[-1]["op"] == "open":
        raise ValueError("Bước cuối cần đóng ứng dụng hoặc chờ cửa sổ")
    plan = []
    for index, step in enumerate(action, 1):
        key = step["app"]
        try:
            if key.startswith("/"):
                launch, main = target(key)
            elif re.fullmatch(r"(MAIN_APP|UPDATE_APP|APP_[A-Z0-9_]{1,48})", key):
                if cfg is None:
                    try:
                        lines = Path("/etc/factorymonitor/apps.conf").read_text(encoding="utf-8").splitlines()
                    except FileNotFoundError as exc:
                        raise ValueError("Case dùng tên ứng dụng cũ. Hãy sửa case và nhập đường dẫn tuyệt đối tới ứng dụng.") from exc
                    cfg = dict(line.split("=", 1) for line in lines if "=" in line)
                launch, main = target(cfg.get(key))
            else:
                raise ValueError("Đường dẫn ứng dụng không hợp lệ")
            prefix = "MAIN" if key == "MAIN_APP" else key
            if not key.startswith("/") and cfg.get(prefix+"_EXECUTABLE"):
                main = Path(cfg[prefix+"_EXECUTABLE"]).expanduser().resolve(strict=True)
            title = step.get("title") or (cfg.get(prefix+"_WINDOW_TITLE","") if not key.startswith("/") else "")
            op = step["op"]
            if op not in ("close","open","wait") or (op=="wait" and not title):
                raise ValueError("Kiểm tra hành động và tiêu đề cửa sổ")
            if op != "open":
                validate_program(main)
        except FileNotFoundError as exc:
            raise ValueError(f"Bước {index}: Không tìm thấy file {key}") from exc
        except (ValueError, KeyError, configparser.Error) as exc:
            raise ValueError(f"Bước {index}: {exc}") from exc
        plan.append((op,key,launch,main,title))
    if windows is None and any(op == "wait" for op, *_ in plan):
        windows = Windows()
    for index,(op,key,launch,main,title) in enumerate(plan,1):
        report({"open":"opening","close":"closing","wait":"waiting"}[op],f"Bước {index}/{len(plan)} · {key}")
        if op=="open":
            subprocess.Popen(launch,start_new_session=True,stdin=subprocess.DEVNULL)
        elif op=="close":
            close_program(main)
        else:
            wait_window(main,title,windows)


def validate_program(main):
    # Never identify applications by a shared interpreter or terminal executable.
    with main.open("rb") as stream:
        native = stream.read(4) == b"\x7fELF"
    if main.name.startswith(("python","bash","gnome-terminal","kgx","gjs","node","java","sh","env","electron")) or not native:
        raise ValueError("Không xác định được tiến trình GUI từ đường dẫn này")


def close_program(main):
    old = matching(main)
    processes = set(old)
    for proc in old:
        try:
            processes.update(proc.children(recursive=True))
        except psutil.NoSuchProcess:
            pass
    for proc in processes:
        try:
            proc.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(processes, timeout=20)
    if alive or matching(main):
        raise RuntimeError("Ứng dụng hoặc tiến trình con vẫn đang chạy")


def wait_window(main,title,windows):
    deadline = time.monotonic()+120
    while time.monotonic()<deadline:
        if windows.visible({p.pid for p in matching(main)},title):
            return
        time.sleep(1)
    raise RuntimeError("Hết thời gian chờ cửa sổ chính xuất hiện")


def run_job(client, job):
    def report(state, detail):
        client.post(f"/api/v1/agents/automation/{job['id']}/progress",
                    json={"state": state, "detail": detail[:300]}).raise_for_status()
    try:
        execute(job["action"], report, None)
    except Exception as exc:
        log.warning("Tác vụ %s thất bại: %s", job["id"], exc)
        report("failed", str(exc))
    else:
        report("success", "")


def worker(config):
    with httpx.Client(base_url=config["server_url"],verify=config.get("ca_file") or True,
                      headers={"Authorization":"Bearer "+config["credential"]},timeout=10) as client:
        while True:
            try:
                job = client.post("/api/v1/agents/automation/claim").raise_for_status().json()
                if job:
                    run_job(client, job)
            except httpx.HTTPError as exc:
                log.warning("Kết nối automation thất bại: %s", exc)
            time.sleep(3)
