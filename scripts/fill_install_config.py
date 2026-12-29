"""Add generated enrollment details to the shared installer config on the Server."""
import argparse
import os
import re
import tempfile
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("--config", type=Path, required=True)
p.add_argument("--host", required=True)
p.add_argument("--port", type=int, required=True)
p.add_argument("--fingerprint", required=True)
args = p.parse_args()
token = os.environ["FM_SETUP_TOKEN"]
fingerprint = args.fingerprint.replace(":", "").lower()
if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", args.host) or not 1 <= args.port <= 65535
        or not re.fullmatch(r"[0-9a-f]{64}", fingerprint)
        or not re.fullmatch(r"[0-9a-f]{48}", token)):
    p.error("Invalid Server configuration")
path = args.config
if path.is_symlink() or (path.exists() and not path.is_file()):
    p.error("Expected a regular installer config file")
stat = path.stat() if path.exists() else path.parent.stat()
temp = None
try:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        os.fchmod(out.fileno(), 0o600)
        os.fchown(out.fileno(), stat.st_uid, stat.st_gid)
        out.write(f"SERVER_HOST={args.host}\nPORT={args.port}\nCA_SHA256={fingerprint}\nENROLLMENT_TOKEN={token}\n")
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                if re.match(r"^APP_[A-Z0-9_]+=", line) or line.partition("=")[0] in {"MAIN_APP","UPDATE_APP","MAIN_WINDOW_TITLE","MAIN_EXECUTABLE"}:
                    out.write(line + "\n")
        out.flush()
        os.fsync(out.fileno())
    temp.replace(path)
finally:
    if temp:
        temp.unlink(missing_ok=True)
