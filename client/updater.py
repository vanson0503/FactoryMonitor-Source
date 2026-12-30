import base64
import ast
import hashlib
import json
import os
import platform
import stat
import sys
import zipfile
from pathlib import Path, PurePosixPath
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from packaging.version import Version
from shared.protocol import VERSION
from .config import atomic_json
from .files import file_hash


def platform_tag():
    return f"{sys.platform}-{platform.machine().lower()}-py{sys.version_info.major}{sys.version_info.minor}"


def verify(public_key, manifest, signature):
    if set(manifest) != {"version", "platform", "sha256", "size"}:
        raise ValueError("Manifest không hợp lệ")
    if manifest["platform"] != platform_tag():
        raise ValueError("Sai nền tảng")
    if Version(manifest["version"]) == Version(VERSION):
        raise ValueError("Phiên bản đã khớp")
    if not isinstance(manifest["sha256"], str) or len(manifest["sha256"]) != 64:
        raise ValueError("Hash không hợp lệ")
    if type(manifest["size"]) is not int or not 0 < manifest["size"] <= 1024**3:
        raise ValueError("Kích thước không hợp lệ")
    try:
        key = serialization.load_pem_public_key(Path(public_key).read_bytes())
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError()
        payload = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
        key.verify(base64.b64decode(signature, validate=True), payload)
    except Exception as exc:
        raise ValueError("Chữ ký không hợp lệ") from exc


def extract_release(archive, dest):
    dest = Path(dest)
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        if len(infos) > 10000 or sum(i.file_size for i in infos) > 256 * 1024**2:
            raise ValueError("ZIP quá lớn")
        for item in infos:
            p = PurePosixPath(item.filename)
            if (not p.parts or p.parts[0] not in ("client", "shared") or p.is_absolute()
                or ".." in p.parts or "\\" in item.filename or ":" in item.filename
                or stat.S_ISLNK(item.external_attr >> 16)):
                raise ValueError("Đường dẫn ZIP không hợp lệ")
        names = {i.filename for i in infos}
        required = {"client/main.py", "client/version.py", "shared/protocol.py"}
        if not required.issubset(names):
            raise ValueError("ZIP thiếu mã Agent")
        if any(z.getinfo(name).file_size == 0 for name in required):
            raise ValueError("ZIP chứa file Agent rỗng")
        dest.mkdir(parents=True, exist_ok=False)
        z.extractall(dest)
        dest.chmod(0o755)
        for path in dest.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)


def stage_update(client, cfg, job):
    if not os.environ.get("FM_INSTALL_DIR"):
        raise ValueError("Cập nhật cần supervisor và FM_INSTALL_DIR")
    if not cfg.public_key:
        raise ValueError("Chưa cấu hình khóa xác minh")
    root = Path(os.environ["FM_INSTALL_DIR"]).resolve()
    m = job["manifest"]
    verify(cfg.public_key, m, job["signature"])
    releases = root / "releases"
    releases.mkdir(parents=True, exist_ok=True)
    archive = releases / (job["id"] + ".zip.part")
    with client.stream("GET", "/api/v1/agents/updates/" + job["id"] + "/package") as response:
        response.raise_for_status()
        size = 0
        with archive.open("wb") as f:
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > m["size"]:
                    raise ValueError("Gói cập nhật quá lớn")
                f.write(chunk)
    if size != m["size"] or file_hash(archive) != m["sha256"]:
        archive.unlink(missing_ok=True)
        raise ValueError("Checksum gói cập nhật sai")
    dest = releases / job["id"]
    try:
        extract_release(archive, dest)
        tree = ast.parse((dest / "client/version.py").read_text(encoding="utf-8"))
        versions = [node.value.value for node in tree.body if isinstance(node, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "VERSION" for t in node.targets)
                    and isinstance(node.value, ast.Constant)]
        if versions != [m["version"]]:
            raise ValueError("Phiên bản trong gói không khớp manifest")
    except (zipfile.BadZipFile, FileExistsError) as exc:
        raise ValueError("ZIP không hợp lệ hoặc release đã tồn tại") from exc
    finally:
        archive.unlink(missing_ok=True)
    atomic_json(root / "pending.json", {"job": job["id"], "release": str(dest.relative_to(root))})
