"""Sign a code-only release using an offline Ed25519 private key."""
import argparse
import base64
import hashlib
import json
import platform
import re
import sys
import zipfile
from pathlib import Path
from packaging.version import Version
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--source", type=Path, default=Path("."))
    p.add_argument("--key", type=Path, required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--platform", default=f"{sys.platform}-{platform.machine().lower()}-py{sys.version_info.major}{sys.version_info.minor}")
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    Version(args.version)
    key = serialization.load_pem_private_key(args.key.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        p.error("Cần khóa Ed25519")
    args.output.mkdir(parents=True, exist_ok=True)
    archive = args.output / "agent.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for directory in ("client", "shared"):
            for path in sorted((args.source / directory).rglob("*.py")):
                if "__pycache__" not in path.parts:
                    relative = path.relative_to(args.source).as_posix()
                    if relative == "client/version.py":
                        source = path.read_text(encoding="utf-8")
                        source, count = re.subn(r'^VERSION = ".*"$', f'VERSION = "{args.version}"',
                                                source, count=1, flags=re.MULTILINE)
                        if count != 1:
                            p.error("Không tìm thấy VERSION")
                        z.writestr(relative, source)
                    elif relative == "shared/protocol.py":
                        source = path.read_text(encoding="utf-8")
                        marker = "from client.version import VERSION"
                        if source.count(marker) != 1:
                            p.error("Không tìm thấy VERSION trong shared/protocol.py")
                        z.writestr(relative, source.replace(marker, f'VERSION = "{args.version}"'))
                    else:
                        z.write(path, relative)
    with archive.open("rb") as f:
        digest = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
        sha = digest.hexdigest()
    manifest = dict(version=args.version, platform=args.platform, sha256=sha, size=archive.stat().st_size)
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (args.output / "signature.txt").write_text(base64.b64encode(key.sign(payload)).decode(), encoding="ascii")


if __name__ == "__main__":
    main()
