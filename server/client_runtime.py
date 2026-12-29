"""Serve the pinned GNOME Remote dependencies to enrolled Linux agents."""
import os
import tempfile
import threading
import zipfile
from pathlib import Path

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse
from shared.client_runtime import ENDPOINT, PLATFORM, REPO_SUM, WHEEL_SUM, repository_files

_lock = threading.Lock()


def runtime_archive(settings):
    source = Path(settings.client_source_dir).resolve() / "client-runtime-bundle"
    cache = Path(settings.data_dir) / "client-runtime"
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / ("ubuntu-26.04-amd64-" + REPO_SUM + "-" + WHEEL_SUM + ".zip")
    with _lock:
        if archive.is_file():
            return archive
        files = repository_files(source)
        fd, temporary = tempfile.mkstemp(dir=cache, suffix=".tmp")
        os.close(fd)
        try:
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as out:
                for name in sorted(files):
                    out.write(source / name, name)
            os.replace(temporary, archive)
        finally:
            Path(temporary).unlink(missing_ok=True)
    return archive


def install_client_runtime(app, settings, agent):
    @app.get(ENDPOINT)
    def download_runtime(device=Depends(agent)):
        if device.agent_platform != PLATFORM:
            raise HTTPException(409, "Nền tảng Agent không được hỗ trợ")
        try:
            archive = runtime_archive(settings)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            raise HTTPException(503, "Kho phụ thuộc Remote chưa sẵn sàng") from exc
        return FileResponse(archive, media_type="application/zip", filename="factorymonitor-remote-runtime.zip")
