import argparse
import subprocess
import venv
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--venv", type=Path, required=True)
p.add_argument("--wheels", type=Path, required=True)
p.add_argument("--requirements", type=Path, required=True)
args = p.parse_args()
if not args.wheels.is_dir():
    p.error("Không tìm thấy thư mục wheel")
if args.venv.exists() and any(args.venv.iterdir()):
    p.error("Thư mục venv đã có dữ liệu; hãy chọn thư mục mới")
venv.create(args.venv, with_pip=True)
python = args.venv / "bin/python"
subprocess.run([str(python), "-m", "pip", "install", "--no-index", "--only-binary=:all:",
                "--find-links", str(args.wheels), "-r", str(args.requirements)], check=True)
subprocess.run([str(python), "-m", "pip", "check"], check=True)
