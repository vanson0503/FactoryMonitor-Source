"""Stable desktop launcher. Restart the helper when the signed release changes."""
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    lock_path = Path(os.environ.get("XDG_RUNTIME_DIR", str(Path.home() / ".cache"))) / "factorymonitor-remote-launcher.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        stopping = False

        def stop(*_):
            nonlocal stopping
            stopping = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        child = None
        try:
            while not stopping:
                if subprocess.run(["systemctl", "is-active", "--quiet", "factorymonitor-agent.service"],
                                  check=False).returncode != 0:
                    time.sleep(2)
                    continue
                release = (root / json.loads((root / "active.json").read_text(encoding="utf-8"))["release"]).resolve()
                if not release.is_relative_to((root / "releases").resolve()):
                    raise ValueError("Invalid release")
                child = subprocess.Popen([sys.executable, "-m", "client.remote_desktop", "--config", sys.argv[1]],
                                         cwd=release, env=os.environ.copy())
                while child.poll() is None and not stopping:
                    time.sleep(1)
                    current = (root / json.loads((root / "active.json").read_text(encoding="utf-8"))["release"]).resolve()
                    if current != release:
                        break
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                if not stopping:
                    time.sleep(3)
        finally:
            if child and child.poll() is None:
                child.terminate()


if __name__ == "__main__":
    main()
