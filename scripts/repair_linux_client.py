"""Recover an installed Linux Agent from a trusted local source tree."""
import ast
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

INSTALL = Path("/opt/factorymonitor")
SERVICE = "factorymonitor-agent"
MARKERS = ("pending.json", "trial.json", "health", "result.json", "stop")
REQUIRED = ("client/main.py", "client/version.py", "client/supervisor.py",
            "client/remote_launcher.py", "client/config.py", "client/lock.py",
            "client/automation.py", "shared/protocol.py")


def validate_source(source):
    for name in REQUIRED:
        path = source / name
        if not path.is_file() or path.is_symlink() or not path.stat().st_size:
            raise ValueError("Source thiếu hoặc rỗng: " + name)
    entry = ast.parse((source / "client/main.py").read_text(encoding="utf-8"))
    if not any(isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
               and isinstance(n.test.left, ast.Name) and n.test.left.id == "__name__"
               and len(n.test.comparators) == 1
               and isinstance(n.test.comparators[0], ast.Constant)
               and n.test.comparators[0].value == "__main__" for n in entry.body):
        raise ValueError("client/main.py thiếu điểm khởi chạy")
    tree = ast.parse((source / "client/version.py").read_text(encoding="utf-8"))
    versions = [n.value.value for n in tree.body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "VERSION" for t in n.targets)
                and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)]
    if len(versions) != 1 or not re.fullmatch(r"\d+\.\d+\.\d+", versions[0]):
        raise ValueError("Phiên bản Client không hợp lệ")
    for folder in ("client", "shared"):
        for path in (source / folder).rglob("*.py"):
            if path.is_symlink():
                raise ValueError("Source chứa liên kết: " + str(path))
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return versions[0]


def stage_release(source, root):
    release = root / "releases" / ("recovery-" + str(uuid.uuid4()))
    release.mkdir(parents=True, mode=0o755)
    release.chmod(0o755)
    for folder in ("client", "shared"):
        for path in (source / folder).rglob("*.py"):
            target = release / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            directory = target.parent
            while directory != release:
                directory.chmod(0o755)
                directory = directory.parent
            shutil.copyfile(path, target)
            target.chmod(0o644)
    return release


def atomic_write(path, content):
    temp = path.with_name(path.name + ".repair-tmp")
    try:
        with temp.open("wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        temp.chmod(0o644)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def systemctl(*args):
    return subprocess.run(["systemctl", *args], check=True, capture_output=True, text=True).stdout.strip()


def service_healthy():
    pid = systemctl("show", SERVICE, "-p", "MainPID", "--value")
    if not pid.isdecimal() or pid == "0":
        return ""
    try:
        children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
        for child in children:
            args = Path(f"/proc/{child}/cmdline").read_bytes().split(b"\0")
            if b"client.main" in args:
                return pid
    except (FileNotFoundError, ProcessLookupError):
        pass
    return ""


def wait_healthy():
    previous = ""
    stable = 0
    for _ in range(22):
        time.sleep(1)
        try:
            current = service_healthy()
        except subprocess.CalledProcessError:
            current = ""
        stable = stable + 1 if current and current == previous else 0
        previous = current
        if stable >= 16:
            return
    raise RuntimeError("Agent chưa chạy ổn định sau khôi phục")


def recover(source, root=INSTALL):
    if source.resolve().is_relative_to(root.resolve()):
        raise ValueError("Hãy chạy từ thư mục source bên ngoài thư mục cài đặt")
    version = validate_source(source)
    active = root / "active.json"
    supervisor = root / "supervisor.py"
    old = json.loads(active.read_text(encoding="utf-8"))["release"]
    if not (root / old).resolve().is_relative_to((root / "releases").resolve()):
        raise ValueError("Đường dẫn release hiện tại không hợp lệ")
    if not supervisor.is_file():
        raise ValueError("Thiếu supervisor đã cài")
    release = stage_release(source, root)
    backup = root / ("recovery-backup-" + str(uuid.uuid4()))
    backup.mkdir(mode=0o700)
    print(f"Đang khôi phục Client {version}. Sao lưu tại {backup}", flush=True)
    systemctl("stop", SERVICE)
    try:
        shutil.copy2(active, backup / "active.json")
        shutil.copy2(supervisor, backup / "supervisor.py")
        for name in MARKERS:
            path = root / name
            if path.exists():
                path.replace(backup / name)
        atomic_write(supervisor, (source / "client/supervisor.py").read_bytes())
        atomic_write(active, json.dumps({"release": str(release.relative_to(root))}).encode())
        systemctl("start", SERVICE)
        wait_healthy()
    except BaseException:
        print("Khôi phục lại bản trước do kiểm tra thất bại.", flush=True)
        subprocess.run(["systemctl", "stop", SERVICE], check=False)
        for name in ("active.json", "supervisor.py"):
            if (backup / name).is_file():
                atomic_write(root / name, (backup / name).read_bytes())
        for name in MARKERS:
            if (backup / name).exists():
                (backup / name).replace(root / name)
        subprocess.run(["systemctl", "start", SERVICE], check=False)
        raise
    print(f"Đã khôi phục Client {version}; dịch vụ chạy ổn định. Bản cũ được giữ tại {backup}.")


if __name__ == "__main__":
    if os.geteuid() != 0:
        raise SystemExit("Cần chạy bằng sudo.")
    try:
        recover(Path(__file__).resolve().parents[1])
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit("Khôi phục thất bại: " + str(exc))
