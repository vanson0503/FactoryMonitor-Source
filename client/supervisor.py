"""Stable service launcher. Copy this file into the installation root."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def write_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value), encoding="utf-8")
    tmp.replace(path)


def release_path(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to((root / "releases").resolve()) or not (path / "client/main.py").is_file():
        raise ValueError("Release không hợp lệ")
    return path


def run(root):
    root = Path(root).resolve()
    active = root / "active.json"
    pending = root / "pending.json"
    health = root / "health"
    stop = root / "stop"
    trial = root / "trial.json"
    if trial.exists():
        recovery = json.loads(trial.read_text(encoding="utf-8"))
        write_json(active, {"release": recovery["previous"]})
        write_json(root / "result.json", {"job": recovery["job"], "status": "rolled_back",
                                         "error": "Supervisor khởi động lại trong lúc thử release"})
        pending.unlink(missing_ok=True)
        trial.unlink()
    env = dict(os.environ, FM_INSTALL_DIR=str(root))
    while True:
        current = json.loads(active.read_text(encoding="utf-8"))["release"]
        cwd = release_path(root, current)
        proc = subprocess.Popen([sys.executable, "-m", "client.main"], cwd=cwd, env=env)
        while proc.poll() is None and not stop.exists():
            time.sleep(0.5)
        if stop.exists():
            proc.terminate()
            proc.wait(timeout=15)
            stop.unlink(missing_ok=True)
            return 0
        code = proc.returncode
        if code != 75 or not pending.exists():
            if code == 0:
                print("Agent đã thoát ngoài dự kiến với mã 0.", file=sys.stderr, flush=True)
            return code
        job = json.loads(pending.read_text(encoding="utf-8"))
        try:
            new = job["release"]
            new_cwd = release_path(root, new)
            health.unlink(missing_ok=True)
            write_json(trial, {"previous": current, "job": job["job"]})
            write_json(active, {"release": new})
            candidate = subprocess.Popen([sys.executable, "-m", "client.main"], cwd=new_cwd,
                                         env=dict(env, FM_HEALTH_FILE=str(health)))
            deadline = time.monotonic() + 60
            while not health.exists() and candidate.poll() is None and time.monotonic() < deadline and not stop.exists():
                time.sleep(0.5)
            if health.exists() and candidate.poll() is None:
                write_json(root / "result.json", {"job": job["job"], "status": "completed"})
                trial.unlink(missing_ok=True)
                pending.unlink(missing_ok=True)
                health.unlink(missing_ok=True)
                # Restart without health-file environment after the successful check.
                candidate.terminate()
                candidate.wait(timeout=15)
            else:
                if candidate.poll() is None:
                    candidate.terminate()
                    candidate.wait(timeout=15)
                write_json(active, {"release": current})
                write_json(root / "result.json", {"job": job["job"], "status": "rolled_back",
                                                   "error": "Release mới không gửi heartbeat"})
                trial.unlink(missing_ok=True)
                pending.unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            write_json(active, {"release": current})
            write_json(root / "result.json", {"job": job.get("job", ""), "status": "rolled_back", "error": str(exc)})
            trial.unlink(missing_ok=True)
            pending.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent))
