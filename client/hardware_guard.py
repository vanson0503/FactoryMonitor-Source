"""Bind a workstation installation to its VM or motherboard identity."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import UUID

UNINSTALL_SCRIPT = Path("/opt/factorymonitor/uninstall-on-mismatch.sh")
RUN_DIR = Path("/run")


def _digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def hardware_snapshot(sys_root=Path("/sys")):
    dmi = ""
    try:
        value = (sys_root / "class/dmi/id/product_uuid").read_text().strip()
        parsed = UUID(value)
        if parsed.int not in (0, (1 << 128) - 1):
            dmi = _digest(str(parsed))
    except (OSError, ValueError):
        pass
    macs = set()
    for nic in (sys_root / "class/net").glob("*"):
        if not (nic / "device").exists():
            continue
        try:
            assign_type = (nic / "addr_assign_type").read_text().strip()
            address = (nic / "address").read_text().strip().lower()
        except OSError:
            continue
        if assign_type == "0" and re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", address):
            if address != "00:00:00:00:00:00":
                macs.add(_digest(address))
    if not dmi and not macs:
        raise RuntimeError("Không đọc được UUID phần cứng hoặc MAC cố định")
    return {"system_uuid": dmi, "macs": sorted(macs)}


def hardware_matches(saved, current):
    old_dmi, new_dmi = saved.get("system_uuid"), current.get("system_uuid")
    if old_dmi and new_dmi and old_dmi != new_dmi:
        return False
    old_macs, new_macs = set(saved.get("macs", [])), set(current.get("macs", []))
    if old_macs and new_macs and old_macs.isdisjoint(new_macs):
        return False
    if old_dmi and new_dmi or old_macs and new_macs:
        return True
    raise RuntimeError("Không đủ thông tin phần cứng để xác minh máy trạm")


def schedule_uninstall():
    if not UNINSTALL_SCRIPT.is_file():
        raise RuntimeError("Thiếu script gỡ Agent trên máy nhân bản")
    fd, path = tempfile.mkstemp(prefix="factorymonitor-uninstall-", suffix=".sh", dir=RUN_DIR)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(UNINSTALL_SCRIPT.read_bytes())
        os.chmod(path, 0o700)
        subprocess.run(["systemd-run", "--collect", f"--unit=factorymonitor-clone-cleanup-{os.getpid()}",
                        "/bin/bash", path], check=True)
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise


def main():
    if os.geteuid() != 0:
        raise RuntimeError("Cần quyền root để xác minh phần cứng")
    config = Path(os.environ.get("FM_DATA_DIR", "/var/lib/factorymonitor/agent")) / "config/device.json"
    saved = json.loads(config.read_text(encoding="utf-8")).get("hardware_identity")
    if not saved:
        raise RuntimeError("Thiếu định danh phần cứng đã lưu; cần cài lại Agent")
    if not hardware_matches(saved, hardware_snapshot()):
        schedule_uninstall()
        raise RuntimeError("Phần cứng khác máy đã cài. Đã lên lịch gỡ Agent trên máy này")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr, flush=True)
        raise SystemExit(1)
