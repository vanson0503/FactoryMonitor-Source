"""Package a locally edited client tree for registered workstation platforms."""
import ast
import base64
import hashlib
import io
import json
import re
from uuid import uuid4
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging.version import Version
from .database import Release

SUPPORTED_PLATFORM = re.compile(r"linux-x86_64-py312\Z")


def source_version(root: Path):
    path = root / "client/version.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    versions = [node.value.value for node in tree.body if isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "VERSION" for target in node.targets)
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)]
    if len(versions) != 1 or len(versions[0]) > 64:
        raise ValueError("client/version.py cần một VERSION hợp lệ")
    Version(versions[0])
    return versions[0]


def build_local_release(settings, platform, version):
    root = Path(settings.client_source_dir).resolve()
    for name in ("client/main.py", "client/version.py", "shared/protocol.py"):
        path = root / name
        if not path.is_file() or not path.stat().st_size:
            raise ValueError("Source Client thiếu hoặc rỗng: " + name)
    entry = ast.parse((root / "client/main.py").read_text(encoding="utf-8"))
    if not any(isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
               and isinstance(n.test.left, ast.Name) and n.test.left.id == "__name__"
               and len(n.test.comparators) == 1
               and isinstance(n.test.comparators[0], ast.Constant)
               and n.test.comparators[0].value == "__main__" for n in entry.body):
        raise ValueError("client/main.py thiếu điểm khởi chạy")
    key = serialization.load_pem_private_key(Path(settings.release_signing_key).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Khóa ký Agent không hợp lệ")
    public = serialization.load_pem_public_key(Path(settings.release_public_key).read_bytes())
    if key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw) != public.public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw):
        raise ValueError("Khóa ký và khóa xác minh không khớp")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
        for folder in ("client", "shared"):
            for path in sorted((root / folder).rglob("*.py")):
                if "__pycache__" in path.parts or path.is_symlink() or not path.resolve().is_relative_to(root):
                    continue
                relative = path.relative_to(root).as_posix()
                if relative == "shared/protocol.py":
                    code = path.read_text(encoding="utf-8")
                    marker = "from client.version import VERSION"
                    if code.count(marker) != 1:
                        raise ValueError("shared/protocol.py thiếu khai báo phiên bản")
                    output.writestr(relative, code.replace(marker, f'VERSION = "{version}"'))
                else:
                    output.write(path, relative)
    if source_version(root) != version:
        raise ValueError("VERSION thay đổi trong lúc đóng gói; sẽ thử lại")
    content = archive.getvalue()
    if not 0 < len(content) <= settings.max_file_bytes:
        raise ValueError("Gói Agent vượt giới hạn")
    with zipfile.ZipFile(io.BytesIO(content)) as check:
        if not {"client/main.py", "client/version.py", "shared/protocol.py"}.issubset(check.namelist()):
            raise ValueError("Thư mục client hoặc shared thiếu mã cần thiết")
    manifest = {"version": version, "platform": platform, "sha256": hashlib.sha256(content).hexdigest(),
                "size": len(content)}
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    signature = base64.b64encode(key.sign(payload)).decode("ascii")
    return content, manifest, signature


def publish_local_releases(settings, db, platforms):
    root = Path(settings.client_source_dir).resolve()
    version = source_version(root)
    prepared = [(platform, *build_local_release(settings, platform, version)) for platform in platforms]
    releases = []
    for platform, content, manifest, signature in prepared:
        target = settings.data_dir / "releases" / manifest["sha256"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            temp = target.with_name(str(uuid4()) + ".tmp")
            try:
                temp.write_bytes(content)
                temp.replace(target)
            finally:
                temp.unlink(missing_ok=True)
        release = Release(version=version, platform=platform, manifest=manifest, signature=signature)
        db.add(release)
        releases.append(release)
    db.commit()
    return releases
