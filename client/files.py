import os
import string
import zipfile
from pathlib import Path
from uuid import UUID
from shared.paths import valid_relative, valid_machine_path
from shared.hashing import sha256_stream
from .config import data_dir

CHUNK = 1024 * 1024


def file_hash(path):
    with Path(path).open("rb") as f:
        return sha256_stream(f)


def safe_target(root, relative):
    if not valid_relative(relative):
        raise ValueError("Đường dẫn không hợp lệ")
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Đường dẫn ngoài phạm vi")
    return path


def machine_target(virtual):
    if not valid_machine_path(virtual):
        raise ValueError("Đường dẫn máy trạm không hợp lệ")
    if os.name == "nt":
        if len(virtual) < 3 or virtual[1:3] != ":/":
            raise ValueError("Máy Windows cần đường dẫn ổ đĩa")
        root = Path(virtual[:3]).resolve()
        parts = virtual[3:].split("/") if len(virtual) > 3 else []
    else:
        if not virtual.startswith("/"):
            raise ValueError("Máy Linux cần đường dẫn bắt đầu bằng /")
        root = Path("/")
        parts = virtual[1:].split("/") if len(virtual) > 1 else []
    target = root.joinpath(*parts).resolve()
    if not target.is_relative_to(root):
        raise ValueError("Đường dẫn vượt khỏi ổ đĩa")
    return target


def list_machine_directory(virtual):
    if virtual == "":
        if os.name == "nt":
            entries = [dict(name=f"{letter}:\\", path=f"{letter}:/", kind="directory", size=None)
                       for letter in string.ascii_uppercase if Path(f"{letter}:/").is_dir()]
        else:
            entries = [dict(name="/", path="/", kind="directory", size=None)]
        return {"path": "", "entries": entries, "truncated": False}
    folder = machine_target(virtual)
    if not folder.is_dir():
        raise ValueError("Thư mục không tồn tại")
    entries = []
    with os.scandir(folder) as children:
        for child in children:
            if child.is_symlink() or not valid_relative(child.name):
                continue
            try:
                is_dir = child.is_dir(follow_symlinks=False)
                is_file = child.is_file(follow_symlinks=False)
                if not (is_dir or is_file):
                    continue
                size = None if is_dir else child.stat(follow_symlinks=False).st_size
            except OSError:
                continue
            entries.append(dict(name=child.name, path=virtual.rstrip("/") + "/" + child.name,
                                kind="directory" if is_dir else "file", size=size))
            if len(entries) > 500:
                break
    entries.sort(key=lambda item: (item["kind"] != "directory", item["name"].casefold()))
    return {"path": virtual, "entries": entries[:500], "truncated": len(entries) > 500}


def folder_archive(folder, transfer_id):
    cache = data_dir() / "transfer-cache"
    cache.mkdir(parents=True, exist_ok=True)
    if folder == Path(folder.anchor):
        raise ValueError("Không thể đóng gói toàn bộ ổ đĩa")
    archive = cache / (str(UUID(transfer_id)) + ".zip")
    if archive.exists():
        return archive
    if not folder.is_dir():
        raise ValueError("Thư mục nguồn không tồn tại")
    temp = archive.with_suffix(".tmp")
    label = folder.name or (folder.drive.replace(":", "") if folder.drive else "root")
    try:
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as output:
            output.writestr(label + "/", "")
            count, total = 0, 0
            for root, dirs, files in os.walk(folder, followlinks=False):
                dirs[:] = [d for d in dirs if not (Path(root) / d).is_symlink()
                           and (Path(root) / d).resolve() != cache.resolve()]
                if Path(root) != folder:
                    relative_dir = Path(root).relative_to(folder).as_posix()
                    if not valid_relative(relative_dir):
                        raise ValueError("Tên thư mục không hợp lệ cho ZIP")
                    output.writestr(label + "/" + relative_dir + "/", "")
                for name in files:
                    source = Path(root) / name
                    if source.is_symlink() or not source.is_file():
                        continue
                    count += 1
                    if count > 10000:
                        raise ValueError("Thư mục có quá nhiều file")
                    relative = source.relative_to(folder).as_posix()
                    if not valid_relative(relative):
                        raise ValueError("Tên file không hợp lệ cho ZIP")
                    total += source.stat().st_size
                    if total > 1024**3:
                        raise ValueError("Thư mục vượt 1 GB")
                    output.write(source, label + "/" + relative)
                    if temp.stat().st_size > 1024**3:
                        raise ValueError("Thư mục ZIP vượt 1 GB")
        temp.replace(archive)
    finally:
        temp.unlink(missing_ok=True)
    return archive


def discard_folder_archive(transfer_id):
    (data_dir() / "transfer-cache" / (str(UUID(transfer_id)) + ".zip")).unlink(missing_ok=True)


def transfer(client, cfg, job):
    target = machine_target(job["path"]) if valid_machine_path(job["path"]) else safe_target(cfg.allowed_root, job["path"])
    base = "/api/v1/agents/transfers/" + job["id"]
    if job["direction"] == "send":
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + "." + job["id"] + ".part")
        if part.is_symlink():
            raise ValueError("File tạm không được là liên kết")
        if target.exists():
            if target.is_file() and file_hash(target) == job["checksum"]:
                client.post(base + "/finish", json={"checksum": job["checksum"]}).raise_for_status()
                return
            raise ValueError("File đích đã tồn tại")
        offset = part.stat().st_size if part.exists() else 0
        if offset > job["size"]:
            part.unlink()
            offset = 0
        with part.open("ab") as f:
            while offset < job["size"]:
                r = client.get(base + "/chunk", params={"offset": offset})
                r.raise_for_status()
                if not r.content or offset + len(r.content) > job["size"]:
                    raise ValueError("Chunk không hợp lệ")
                f.write(r.content)
                f.flush()
                offset += len(r.content)
                client.post(base + "/progress", json={"offset": offset}).raise_for_status()
        if file_hash(part) != job["checksum"]:
            part.unlink(missing_ok=True)
            raise ValueError("Checksum file tải xuống sai")
        part.replace(target)
        client.post(base + "/finish", json={"checksum": job["checksum"]}).raise_for_status()
    elif job["direction"] == "receive":
        archive = None
        if job.get("kind") == "directory":
            archive = folder_archive(target, job["id"])
            target = archive
        if not target.is_file():
            raise ValueError("Không tìm thấy file nguồn")
        before = target.stat()
        offset = job["offset"]
        if offset > before.st_size:
            raise ValueError("File nguồn đã thay đổi")
        with target.open("rb") as f:
            f.seek(offset)
            while chunk := f.read(CHUNK):
                r = client.put(base + "/chunk", params={"offset": offset}, content=chunk)
                r.raise_for_status()
                offset = r.json()["offset"]
        checksum = file_hash(target)
        after = target.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError("File nguồn thay đổi trong khi truyền")
        client.post(base + "/finish", json={"checksum": checksum}).raise_for_status()
        if archive:
            archive.unlink(missing_ok=True)
    else:
        raise ValueError("Chiều truyền không hợp lệ")
