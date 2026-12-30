"""Prepare a stable installation layout; register the device separately."""
import argparse
import ast
import hashlib
import json
import shutil
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--install-dir", required=True, type=Path)
    args = parser.parse_args()
    root = args.install_dir.resolve()
    source = Path(__file__).resolve().parents[1]
    if root == source or source.is_relative_to(root):
        parser.error("Chọn thư mục cài đặt riêng với source")
    if (root / "active.json").exists():
        parser.error("Đã có bản cài đặt; không ghi đè")
    required = ("client/main.py", "client/version.py", "client/supervisor.py",
                "client/remote_launcher.py", "client/hardware_guard.py",
                "client/uninstall-on-mismatch.sh", "shared/protocol.py")
    for name in required:
        path = source / name
        if not path.is_file() or not path.stat().st_size:
            parser.error("Source thiếu hoặc rỗng: " + name)
        if path.suffix == ".py":
            ast.parse(path.read_text(encoding="utf-8"), filename=name)
    release = root / "releases" / "initial"
    release.mkdir(parents=True, exist_ok=False)
    try:
        for name in ("client", "shared"):
            shutil.copytree(source / name, release / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (root / "releases").chmod(0o755)
        release.chmod(0o755)
        for path in release.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
        for name in required:
            if hashlib.sha256((source / name).read_bytes()).digest() != hashlib.sha256((release / name).read_bytes()).digest():
                raise ValueError("File sau khi chép không khớp: " + name)
    except BaseException:
        shutil.rmtree(release)
        raise
    shutil.copy2(source / "client" / "supervisor.py", root / "supervisor.py")
    shutil.copy2(source / "client" / "remote_launcher.py", root / "remote_launcher.py")
    shutil.copy2(source / "client" / "hardware_guard.py", root / "hardware_guard.py")
    shutil.copy2(source / "client" / "uninstall-on-mismatch.sh", root / "uninstall-on-mismatch.sh")
    (root / "supervisor.py").chmod(0o644)
    (root / "remote_launcher.py").chmod(0o644)
    (root / "hardware_guard.py").chmod(0o644)
    (root / "uninstall-on-mismatch.sh").chmod(0o700)
    (root / "active.json").write_text(json.dumps({"release": "releases/initial"}), encoding="utf-8")
    (root / "active.json").chmod(0o644)
    print("Agent layout prepared. See docs/DEPLOYMENT.md.")


if __name__ == "__main__":
    main()
