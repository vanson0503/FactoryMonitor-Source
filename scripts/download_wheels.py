"""Refresh Python wheels on Linux x86-64 with Python 3.12 and Internet access."""
import argparse
import platform
import subprocess
import sys
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("target", choices=("server", "client-remote"))
args = parser.parse_args()
if sys.platform != "linux" or platform.machine() != "x86_64" or sys.version_info[:2] != (3, 12):
    parser.error("Requires Linux x86_64 with Python 3.12")
root = Path(__file__).resolve().parents[1]
out = root / "wheels" / args.target / "py312-linux-x86_64"
out.mkdir(parents=True, exist_ok=True)
subprocess.run([sys.executable, "-m", "pip", "download", "--only-binary=:all:",
                "-r", str(root / "requirements" / (args.target + ".txt")), "-d", str(out)], check=True)
