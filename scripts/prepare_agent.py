"""Prepare a stable installation layout; register the device separately."""
import argparse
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
    release = root / "releases" / "initial"
    release.mkdir(parents=True, exist_ok=False)
    for name in ("client", "shared"):
        shutil.copytree(source / name, release / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(source / "client" / "supervisor.py", root / "supervisor.py")
    shutil.copy2(source / "client" / "remote_launcher.py", root / "remote_launcher.py")
    (root / "active.json").write_text(json.dumps({"release": "releases/initial"}), encoding="utf-8")
    print("Agent layout prepared. See docs/DEPLOYMENT.md.")


if __name__ == "__main__":
    main()
