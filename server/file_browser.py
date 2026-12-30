"""Small, temporary browse requests; directory listings are never stored in the database."""
import os
import string
from pathlib import Path
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from shared.paths import valid_machine_path, valid_relative
from .security import resolve_under


class BrowsePath(BaseModel):
    path: str = Field(default="", max_length=512)


class BrowseResult(BaseModel):
    path: str = Field(max_length=512)
    entries: list[dict] = Field(default_factory=list, max_length=500)
    truncated: bool = False
    error: str = Field(default="", max_length=500)


def server_files_root(settings):
    root = settings.server_file_root or settings.data_dir / "files"
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def server_disk_target(settings, path):
    """Resolve a path on the server host, excluding service credentials and virtual filesystems."""
    if not valid_machine_path(path) or (os.name == "nt" and not (len(path) >= 3 and path[1:3] == ":/")) or (os.name != "nt" and not path.startswith("/")):
        raise HTTPException(400, "Đường dẫn ổ đĩa Server không hợp lệ")
    try:
        target = Path(path).resolve()
        parts = [part.casefold() for part in target.parts]
        protected_names = {".ssh", ".gnupg", ".env", "server.env", "device.json", "remote.json"}
        protected = any(part in protected_names or part.startswith(".env.") for part in parts)
        protected |= target.suffix.casefold() in {".key", ".pem", ".p12", ".pfx", ".db", ".sqlite", ".sqlite3"}
        if os.name != "nt":
            protected |= any(target.is_relative_to(Path(p)) for p in ("/proc", "/sys", "/dev", "/run", "/root", "/etc/factorymonitor", "/etc/ssl/private"))
        for value in (settings.release_signing_key, settings.tls_certificate):
            if value and target == Path(value).resolve():
                protected = True
        data = Path(settings.data_dir).resolve()
        files = Path(settings.server_file_root or settings.data_dir / "files").resolve()
        if target.is_relative_to(data) and not target.is_relative_to(files) and not files.is_relative_to(target):
            protected = True
        if protected:
            raise HTTPException(403, "Đường dẫn hệ thống hoặc thông tin bảo mật được bảo vệ")
        return target
    except OSError as exc:
        raise HTTPException(403, "Server không có quyền truy cập đường dẫn") from exc


def list_server_disks(settings, path):
    if not path:
        roots = [f"{letter}:/" for letter in string.ascii_uppercase if Path(f"{letter}:/").is_dir()] if os.name == "nt" else ["/"]
        return {"path": "", "entries": [dict(name=root, path=root, kind="directory", size=None) for root in roots], "truncated": False}
    folder = server_disk_target(settings, path)
    if not folder.is_dir():
        raise HTTPException(404, "Không tìm thấy thư mục trên Server")
    entries = []
    try:
        for child in folder.iterdir():
            if child.is_symlink() or not valid_relative(child.name):
                continue
            child_path = path.rstrip("/") + "/" + child.name
            try:
                resolved = server_disk_target(settings, child_path)
                is_dir, is_file = resolved.is_dir(), resolved.is_file()
                if not (is_dir or is_file):
                    continue
                size = None if is_dir else resolved.stat().st_size
            except (OSError, HTTPException):
                continue
            entries.append(dict(name=child.name, path=child_path, kind="directory" if is_dir else "file", size=size))
            if len(entries) > 500:
                break
    except OSError as exc:
        raise HTTPException(403, "Server không có quyền đọc thư mục") from exc
    entries.sort(key=lambda item: (item["kind"] != "directory", item["name"].casefold()))
    return {"path": path, "entries": entries[:500], "truncated": len(entries) > 500}


def install_file_browser(app, settings, db, user, admin, agent, get_device):
    requests = {}
    lock = Lock()

    def clear_device_requests(device_id):
        with lock:
            for key, item in list(requests.items()):
                if item["device_id"] == device_id:
                    requests.pop(key, None)

    app.state.clear_device_browse = clear_device_requests

    def tidy():
        instant = monotonic()
        for key, item in list(requests.items()):
            if instant - item["created"] > 120:
                requests.pop(key, None)
            elif item["status"] == "pending" and instant - item["created"] > 30:
                item.update(status="failed", error="Máy trạm chưa phản hồi")

    @app.get("/api/v1/server-files")
    def server_files(path: str = "", account=Depends(user)):
        root = server_files_root(settings)
        if path and not valid_relative(path):
            raise HTTPException(400, "Đường dẫn Server không hợp lệ")
        folder = resolve_under(root, path) if path else root
        if not folder.is_dir():
            raise HTTPException(404, "Không tìm thấy thư mục Server")
        entries = []
        for child in folder.iterdir():
            if child.is_symlink() or not valid_relative(child.name):
                continue
            try:
                is_dir, is_file = child.is_dir(), child.is_file()
                if not (is_dir or is_file):
                    continue
                size = None if is_dir else child.stat().st_size
            except OSError:
                continue
            entries.append(dict(name=child.name, path=(path + "/" if path else "") + child.name,
                                kind="directory" if is_dir else "file", size=size))
            if len(entries) > 500:
                break
        entries.sort(key=lambda item: (item["kind"] != "directory", item["name"].casefold()))
        return {"path": path, "entries": entries[:500], "truncated": len(entries) > 500}

    @app.get("/api/v1/server-disks")
    def server_disks(path: str = "", account=Depends(user)):
        return list_server_disks(settings, path)

    @app.post("/api/v1/devices/{device_id}/browse")
    def browse_device(device_id: int, body: BrowsePath, account=Depends(admin), d=Depends(db)):
        device = get_device(d, device_id)
        if not device.last_seen or device.locked or device.revoked:
            raise HTTPException(409, "Máy trạm chưa kết nối")
        from .database import now
        if (now() - device.last_seen).total_seconds() > settings.device_timeout:
            raise HTTPException(409, "Máy trạm đang offline")
        if body.path and not valid_machine_path(body.path):
            raise HTTPException(400, "Đường dẫn máy trạm không hợp lệ")
        item = dict(id=str(uuid4()), device_id=device_id, path=body.path, status="pending",
                    entries=[], truncated=False, error="", created=monotonic())
        with lock:
            tidy()
            requests[item["id"]] = item
        return {"id": item["id"], "status": item["status"]}

    @app.get("/api/v1/browse/{request_id}")
    def browse_result(request_id: str, account=Depends(user)):
        with lock:
            tidy()
            item = requests.get(request_id)
            if not item:
                raise HTTPException(404, "Yêu cầu duyệt thư mục đã hết hạn")
            return {key: item[key] for key in ("id", "device_id", "path", "status", "entries", "truncated", "error")}

    @app.get("/api/v1/agents/browse/requests")
    def agent_browse_requests(device=Depends(agent)):
        with lock:
            tidy()
            return [{"id": item["id"], "path": item["path"]} for item in requests.values()
                    if item["device_id"] == device.id and item["status"] == "pending"][:10]

    @app.post("/api/v1/agents/browse/{request_id}/result")
    def agent_browse_result(request_id: str, body: BrowseResult, device=Depends(agent)):
        with lock:
            item = requests.get(request_id)
            if not item or item["device_id"] != device.id:
                raise HTTPException(404, "Yêu cầu duyệt thư mục không tồn tại")
            if body.path != item["path"]:
                raise HTTPException(400, "Đường dẫn phản hồi không khớp")
            item.update(status="failed" if body.error else "completed", entries=body.entries,
                        truncated=body.truncated, error=body.error)
        return {"ok": True}
