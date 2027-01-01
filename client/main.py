import argparse
import json
import logging
import os
import platform
import socket
import subprocess
import threading
import time
import zipfile
from pathlib import Path
import httpx
import psutil
from shared.protocol import VERSION
from .config import check_url, data_dir, load_config
from .files import discard_folder_archive, list_machine_directory, transfer
from .lock import agent_lock

log = logging.getLogger("factorymonitor.agent")


def system_info():
    from .updater import platform_tag
    try:
        ip = socket.gethostbyname(socket.gethostname())
    except OSError:
        ip = ""
    return dict(hostname=socket.gethostname(), reported_ip=ip, os=platform.system(),
                python_version=platform.python_version(), agent_version=VERSION, agent_platform=platform_tag(),
                cpu=psutil.cpu_percent(interval=None), ram=psutil.virtual_memory().percent,
                disk=psutil.disk_usage(Path.home().anchor or "/").percent)


def run_once(client, cfg, runtime_error=None):
    heartbeat = client.post("/api/v1/agents/heartbeat", json=system_info())
    heartbeat.raise_for_status()
    health = os.environ.get("FM_HEALTH_FILE")
    if health:
        Path(health).touch()
        return 0, heartbeat.json()["interval"]
    from .time_sync import handle_time_sync
    try:
        handle_time_sync(client)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 404:
            raise
    install_dir = os.environ.get("FM_INSTALL_DIR")
    result_file = Path(install_dir) / "result.json" if install_dir else None
    if result_file and result_file.exists():
        result = json.loads(result_file.read_text(encoding="utf-8"))
        waiting = runtime_error is not None and result["status"] == "completed"
        client.post("/api/v1/agents/updates/" + result["job"] + "/result",
                    json={"status": "staged" if waiting else result["status"],
                          "error": runtime_error[:2000] if waiting else result.get("error", "")}).raise_for_status()
        if not waiting:
            result_file.unlink()
    latest = client.get("/api/v1/agents/releases/latest")
    latest.raise_for_status()
    if latest.json().get("version") and latest.json()["version"] != VERSION:
        claim = client.post("/api/v1/agents/updates/claim", json={"version": VERSION})
        claim.raise_for_status()
    jobs = client.get("/api/v1/agents/jobs")
    jobs.raise_for_status()
    for job in jobs.json()["transfers"]:
        try:
            transfer(client, cfg, job)
        except httpx.TransportError:
            log.warning("Mất kết nối khi truyền %s", job["id"])
        except (ValueError, OSError, httpx.HTTPStatusError) as exc:
            log.warning("Truyền file thất bại %s: %s", job["id"], exc)
            client.post("/api/v1/agents/transfers/" + job["id"] + "/finish", json={"error": str(exc)[:500]})
            if job.get("kind") == "directory":
                discard_folder_archive(job["id"])
    for job in jobs.json()["updates"]:
        if job["manifest"]["version"] == VERSION:
            continue
        from .updater import stage_update
        try:
            stage_update(client, cfg, job)
            return 75, heartbeat.json()["interval"]
        except httpx.TransportError:
            log.warning("Mất kết nối khi tải cập nhật")
        except (ValueError, OSError, httpx.HTTPStatusError) as exc:
            client.post("/api/v1/agents/updates/" + job["id"] + "/result",
                        json={"status": "failed", "error": str(exc)[:2000]})
    return 0, heartbeat.json()["interval"]


def browse_once(client):
    response = client.get("/api/v1/agents/browse/requests")
    response.raise_for_status()
    for job in response.json():
        try:
            result = list_machine_directory(job["path"])
        except (OSError, ValueError) as exc:
            result = {"path": job["path"], "entries": [], "truncated": False, "error": str(exc)[:500]}
        reply = client.post("/api/v1/agents/browse/" + job["id"] + "/result", json=result)
        reply.raise_for_status()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, handlers=[logging.StreamHandler()])
    cfg = load_config()
    url = check_url(cfg.server_url, cfg.allow_local_http)
    options = dict(base_url=url, headers={"Authorization": "Bearer " + cfg.credential},
                   verify=cfg.ca_file or True, timeout=30)
    stop = threading.Event()

    def heartbeat_loop():
        with httpx.Client(**options) as heartbeat_client:
            delay = 10
            while not stop.wait(max(1, min(delay, 60))):
                try:
                    r = heartbeat_client.post("/api/v1/agents/heartbeat", json=system_info())
                    r.raise_for_status()
                    delay = r.json()["interval"]
                except (httpx.HTTPError, OSError) as exc:
                    log.warning("Heartbeat thất bại: %s", exc)
                    delay = min(delay * 2, 60)

    thread = threading.Thread(target=heartbeat_loop, daemon=True)
    def browse_loop():
        with httpx.Client(**options) as browser_client:
            while not stop.wait(1):
                try:
                    browse_once(browser_client)
                except (httpx.HTTPError, OSError) as exc:
                    log.warning("Duyệt thư mục thất bại: %s", exc)
                    stop.wait(5)

    browse_thread = threading.Thread(target=browse_loop, daemon=True)
    if not args.once:
        thread.start()
        browse_thread.start()
    runtime_ready = bool(os.environ.get("FM_HEALTH_FILE")) or args.once
    runtime_error = None if runtime_ready else "Đang cài phụ thuộc Remote"
    runtime_retry = 0.0
    try:
        with httpx.Client(**options) as client:
            delay = 10
            while True:
                try:
                    if not runtime_ready and time.monotonic() >= runtime_retry:
                        from .runtime_setup import ensure_runtime
                        try:
                            ensure_runtime(client, os.environ.get("FM_INSTALL_DIR", ""))
                            runtime_ready = True
                            runtime_error = None
                        except (httpx.HTTPError, OSError, ValueError, RuntimeError,
                                subprocess.SubprocessError, zipfile.BadZipFile) as exc:
                            log.warning("Cài phụ thuộc Remote thất bại: %s", exc)
                            runtime_error = "Cài phụ thuộc Remote thất bại: " + str(exc)
                            runtime_retry = time.monotonic() + 60
                    code, delay = run_once(client, cfg, runtime_error)
                    if code or args.once:
                        return code
                except (httpx.HTTPError, OSError) as exc:
                    log.warning("Kết nối thất bại: %s", exc)
                    if args.once:
                        return 1
                    delay = min(max(delay * 2, 2), 60)
                stop.wait(max(1, min(delay, 60)))
    finally:
        stop.set()


if __name__ == "__main__":
    with agent_lock():
        raise SystemExit(main())
