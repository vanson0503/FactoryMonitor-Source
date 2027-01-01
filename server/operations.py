import hashlib
import json
import shutil
import zipfile
from threading import Lock
from pathlib import Path
from typing import Literal
from uuid import uuid4
from fastapi import Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from .database import Device, Release, RemoteSession, Transfer, UpdateJob, now
from .security import safe_relative
from .security import resolve_under
from .file_browser import server_disk_target, server_files_root
from .local_release import SUPPORTED_PLATFORM, publish_local_releases, source_version
from shared.paths import valid_machine_path, valid_relative
from shared.hashing import sha256_stream

CHUNK = 1024 * 1024


def publish_received_file(settings, transfer, stored_path):
    """Expose received data in the Server file browser without replacing existing files."""
    name = transfer.path.rstrip("/").split("/")[-1]
    if not valid_relative(name):
        raise HTTPException(400, "Tên file nhận không hợp lệ")
    if transfer.kind == "directory":
        name += ".zip"
    folder = resolve_under(server_files_root(settings), f"Downloads/device-{transfer.device_id}")
    folder.mkdir(parents=True, exist_ok=True)
    base = Path(name)
    for index in range(10000):
        candidate = folder / (name if index == 0 else f"{base.stem} ({index}){base.suffix}")
        try:
            out = candidate.open("xb")
        except FileExistsError:
            continue
        try:
            with out, stored_path.open("rb") as inp:
                shutil.copyfileobj(inp, out, CHUNK)
        except Exception:
            candidate.unlink(missing_ok=True)
            raise
        return
    raise HTTPException(409, "Không còn tên file trống trong thư mục nhận")


def canonical(manifest):
    return json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def verify_manifest(settings, manifest, signature):
    import base64
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        key = serialization.load_pem_public_key(Path(settings.release_public_key).read_bytes())
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError()
        key.verify(base64.b64decode(signature, validate=True), canonical(manifest))
    except Exception as exc:
        raise HTTPException(400, "Chữ ký release không hợp lệ") from exc


class TransferRequest(BaseModel):
    device_id: int
    path: str = Field(min_length=1, max_length=512)
    kind: Literal["file", "directory"] = "file"


class SendFromServerRequest(BaseModel):
    device_id: int
    source_path: str = Field(min_length=1, max_length=512)
    destination_dir: str = Field(min_length=1, max_length=512)


class Result(BaseModel):
    status: str
    error: str = Field(default="", max_length=2000)


def install_operations(app, settings, db, user, admin, agent, get_device, transfer_view, transfer_path):
    release_lock = Lock()

    @app.post("/api/v1/transfers/send")
    async def send_file(device_id: int = Form(), path: str = Form(), file: UploadFile = File(),
                        account=Depends(admin), d=Depends(db)):
        get_device(d, device_id)
        safe_relative(path)
        t = Transfer(id=str(uuid4()), device_id=device_id, direction="send", path=path)
        dest = transfer_path(t)
        dest.parent.mkdir(parents=True, exist_ok=True)
        size, sha = 0, hashlib.sha256()
        try:
            with dest.open("wb") as out:
                while chunk := await file.read(CHUNK):
                    size += len(chunk)
                    if size > settings.max_file_bytes:
                        raise HTTPException(413, "File vượt giới hạn")
                    sha.update(chunk)
                    out.write(chunk)
            t.size, t.checksum, t.offset, t.status = size, sha.hexdigest(), 0, "pending"
            d.add(t)
            d.commit()
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        return transfer_view(t)

    @app.post("/api/v1/transfers/receive")
    def receive_file(body: TransferRequest, account=Depends(admin), d=Depends(db)):
        get_device(d, body.device_id)
        if body.kind != "file":
            raise HTTPException(400, "Chỉ được nhận file từ máy trạm")
        if not valid_machine_path(body.path):
            safe_relative(body.path)
        t = Transfer(id=str(uuid4()), device_id=body.device_id, direction="receive", path=body.path,
                     kind=body.kind)
        d.add(t)
        d.commit()
        return transfer_view(t)

    @app.post("/api/v1/transfers/send-from-server")
    def send_from_server(body: SendFromServerRequest, account=Depends(admin), d=Depends(db)):
        get_device(d, body.device_id)
        if not valid_machine_path(body.destination_dir):
            raise HTTPException(400, "Thư mục đích máy trạm không hợp lệ")
        source = (server_disk_target(settings, body.source_path) if valid_machine_path(body.source_path)
                  else resolve_under(server_files_root(settings), body.source_path))
        if not source.is_file() or not valid_relative(source.name):
            raise HTTPException(400, "File nguồn Server không hợp lệ")
        path = body.destination_dir.rstrip("/") + "/" + source.name
        if not valid_machine_path(path):
            raise HTTPException(400, "Đường dẫn đích không hợp lệ")
        t = Transfer(id=str(uuid4()), device_id=body.device_id, direction="send", path=path, kind="file")
        dest = transfer_path(t)
        dest.parent.mkdir(parents=True, exist_ok=True)
        size, sha = 0, hashlib.sha256()
        try:
            with source.open("rb") as inp, dest.open("wb") as out:
                while chunk := inp.read(CHUNK):
                    size += len(chunk)
                    if size > settings.max_file_bytes:
                        raise HTTPException(413, "File vượt giới hạn")
                    sha.update(chunk)
                    out.write(chunk)
            t.size, t.checksum, t.offset, t.status = size, sha.hexdigest(), 0, "pending"
            d.add(t)
            d.commit()
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        return transfer_view(t)

    @app.get("/api/v1/transfers")
    def list_transfers(account=Depends(user), d=Depends(db)):
        return [transfer_view(t) for t in d.scalars(select(Transfer).order_by(Transfer.created_at.desc()).limit(200))]

    def agent_transfer(tid, device, d):
        t = d.get(Transfer, tid)
        if not t or t.device_id != device.id:
            raise HTTPException(404, "Không tìm thấy transfer")
        return t

    @app.get("/api/v1/agents/transfers/{tid}/chunk")
    def download_chunk(tid: str, offset: int = 0, device=Depends(agent), d=Depends(db)):
        t = agent_transfer(tid, device, d)
        if t.direction != "send" or offset < 0 or offset > t.size:
            raise HTTPException(400, "Offset không hợp lệ")
        with transfer_path(t).open("rb") as f:
            f.seek(offset)
            data = f.read(CHUNK)
        return Response(data, media_type="application/octet-stream")

    @app.post("/api/v1/agents/transfers/{tid}/progress")
    def progress(tid: str, body: dict, device=Depends(agent), d=Depends(db)):
        t = agent_transfer(tid, device, d)
        offset = body.get("offset")
        if t.direction != "send" or type(offset) is not int or not 0 <= offset <= t.size:
            raise HTTPException(400, "Offset không hợp lệ")
        t.offset, t.status = offset, "running"
        d.commit()
        return transfer_view(t)

    @app.put("/api/v1/agents/transfers/{tid}/chunk")
    async def upload_chunk(tid: str, request: Request, offset: int, device=Depends(agent), d=Depends(db)):
        t = agent_transfer(tid, device, d)
        if t.direction != "receive" or t.status in ("completed", "failed") or offset != t.offset:
            raise HTTPException(409, "Trạng thái hoặc offset không hợp lệ")
        data = bytearray()
        async for part in request.stream():
            data.extend(part)
            if len(data) > CHUNK:
                raise HTTPException(413, "Chunk quá lớn")
        if t.offset + len(data) > settings.max_file_bytes:
            raise HTTPException(413, "File vượt giới hạn")
        dest = transfer_path(t)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("r+b" if dest.exists() else "w+b") as f:
            f.seek(offset)
            f.write(data)
            f.truncate(offset + len(data))
        t.offset += len(data)
        t.status = "running"
        d.commit()
        return {"offset": t.offset}

    @app.post("/api/v1/agents/transfers/{tid}/finish")
    def finish_transfer(tid: str, body: dict, device=Depends(agent), d=Depends(db)):
        t = agent_transfer(tid, device, d)
        if t.status == "completed":
            return transfer_view(t)
        if body.get("error"):
            t.status = "failed"
        elif t.direction == "receive":
            dest = transfer_path(t)
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.touch()
            with dest.open("rb") as f:
                sha = sha256_stream(f)
            if sha != body.get("checksum"):
                raise HTTPException(400, "Checksum không khớp")
            publish_received_file(settings, t, dest)
            t.size, t.checksum, t.status = t.offset, sha, "completed"
        else:
            if body.get("checksum") != t.checksum:
                raise HTTPException(400, "Checksum không khớp")
            t.offset, t.status = t.size, "completed"
        d.commit()
        return transfer_view(t)

    @app.get("/api/v1/transfers/{tid}/download")
    def download_file(tid: str, account=Depends(user), d=Depends(db)):
        t = d.get(Transfer, tid)
        if not t or t.direction != "receive" or t.status != "completed":
            raise HTTPException(404, "File chưa sẵn sàng")
        name = Path(t.path.rstrip("/")).name.replace(":", "") or "root"
        if t.kind == "directory":
            name += ".zip"
        return FileResponse(transfer_path(t), filename=name)

    @app.post("/api/v1/releases")
    async def publish_release(manifest: str = Form(), signature: str = Form(), file: UploadFile = File(),
                              account=Depends(admin), d=Depends(db)):
        from packaging.version import Version
        try:
            m = json.loads(manifest)
            if set(m) != {"version", "platform", "sha256", "size"}:
                raise ValueError()
            Version(m["version"])
            if not isinstance(m["platform"], str) or not 1 <= len(m["platform"]) <= 80:
                raise ValueError()
            if type(m["size"]) is not int or not 0 < m["size"] <= settings.max_file_bytes:
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise HTTPException(400, "Manifest không hợp lệ")
        verify_manifest(settings, m, signature)
        releases = settings.data_dir / "releases"
        releases.mkdir(parents=True, exist_ok=True)
        tmp = releases / (str(uuid4()) + ".tmp")
        sha, size = hashlib.sha256(), 0
        try:
            with tmp.open("wb") as out:
                while chunk := await file.read(CHUNK):
                    size += len(chunk)
                    if size > m["size"]:
                        raise HTTPException(413, "Release quá lớn")
                    sha.update(chunk)
                    out.write(chunk)
            if size != m["size"] or sha.hexdigest() != m["sha256"]:
                raise HTTPException(400, "Checksum hoặc kích thước sai")
            tmp.replace(releases / sha.hexdigest())
            release = Release(version=m["version"], platform=m["platform"], manifest=m, signature=signature)
            d.add(release)
            d.flush()
            d.commit()
        finally:
            tmp.unlink(missing_ok=True)
        return {"id": release.id, **m}

    @app.get("/api/v1/releases")
    def releases_list(account=Depends(user), d=Depends(db)):
        from packaging.version import Version
        rows = list(d.scalars(select(Release)))
        rows.sort(key=lambda r: (Version(r.version), r.id), reverse=True)
        return [{"id": r.id, **r.manifest} for r in rows]

    @app.get("/api/v1/releases/source")
    def release_source(account=Depends(user), d=Depends(db)):
        try:
            version = source_version(Path(settings.client_source_dir).resolve()) if settings.release_signing_key else None
        except (OSError, ValueError, SyntaxError) as exc:
            return {"version": None, "error": str(exc)}
        return {"version": version, "error": "" if settings.release_signing_key else "Chưa cấu hình khóa ký Agent"}

    @app.post("/api/v1/releases/publish-local")
    def publish_local(account=Depends(admin), d=Depends(db)):
        from packaging.version import Version
        if not settings.release_signing_key or not settings.release_public_key:
            raise HTTPException(503, "Server chưa có khóa ký Agent")
        with release_lock:
            try:
                version = source_version(Path(settings.client_source_dir).resolve())
                platforms = sorted({p for p in d.scalars(select(Device.agent_platform).distinct())
                                    if p and SUPPORTED_PLATFORM.fullmatch(p)})
                if not platforms:
                    raise HTTPException(409, "Chưa có máy trạm với nền tảng được hỗ trợ")
                pending = []
                for platform in platforms:
                    rows = list(d.scalars(select(Release).where(Release.platform == platform)))
                    if rows and max(Version(row.version) for row in rows) > Version(version):
                        raise HTTPException(409, "VERSION thấp hơn bản đã phát hành trên Server")
                    if not any(Version(row.version) == Version(version) for row in rows):
                        pending.append(platform)
                if not pending:
                    raise HTTPException(409, "Hãy tăng VERSION trong client/version.py trước khi phát hành")
                releases = publish_local_releases(settings, d, pending)
            except (OSError, ValueError, SyntaxError, zipfile.BadZipFile) as exc:
                raise HTTPException(400, str(exc)) from exc
        return {"version": version, "platforms": platforms, "release_ids": [r.id for r in releases]}

    @app.get("/api/v1/updates")
    def updates(account=Depends(user), d=Depends(db)):
        return [dict(id=j.id, device_id=j.device_id, release_id=j.release_id, status=j.status, error=j.error)
                for j in d.scalars(select(UpdateJob).order_by(UpdateJob.created_at.desc()).limit(200))]

    def latest_for(d, device):
        from packaging.version import Version
        if not device.agent_platform:
            return None
        releases = list(d.scalars(select(Release).where(Release.platform == device.agent_platform)))
        return max(releases, key=lambda r: (Version(r.version), r.id)) if releases else None

    @app.get("/api/v1/agents/releases/latest")
    def latest_release(device=Depends(agent), d=Depends(db)):
        release = latest_for(d, device)
        return {"version": release.version if release else None, "platform": device.agent_platform}

    class VersionCheck(BaseModel):
        version: str = Field(min_length=1, max_length=64)

    @app.post("/api/v1/agents/updates/claim")
    def claim_update(body: VersionCheck, device=Depends(agent), d=Depends(db)):
        from datetime import timedelta
        from packaging.version import Version, InvalidVersion
        try:
            Version(body.version)
        except InvalidVersion:
            raise HTTPException(400, "Phiên bản Agent không hợp lệ")
        d.execute(select(Device).where(Device.id == device.id).with_for_update()).scalar_one()
        release = latest_for(d, device)
        if not release or Version(release.version) == Version(body.version):
            return {"update": False}
        active = d.scalar(select(UpdateJob).where(UpdateJob.device_id == device.id,
                                                  UpdateJob.status.in_(["pending", "staged"])))
        if active:
            if active.release_id == release.id:
                return {"update": True, "job_id": active.id}
            active.status, active.error = "failed", "Được thay bằng phiên bản mới hơn"
        past = list(d.scalars(select(UpdateJob).where(
            UpdateJob.device_id == device.id, UpdateJob.release_id == release.id
        ).order_by(UpdateJob.created_at.desc())))
        if past and (len(past) >= 3 or past[0].created_at > now() - timedelta(minutes=10)):
            d.commit()
            return {"update": False, "retry_after": "10m" if len(past) < 3 else None}
        job = UpdateJob(id=str(uuid4()), device_id=device.id, release_id=release.id)
        d.add(job)
        d.commit()
        return {"update": True, "job_id": job.id}

    @app.get("/api/v1/agents/jobs")
    def jobs(device=Depends(agent), d=Depends(db)):
        transfers = []
        for t in d.scalars(select(Transfer).where(
                Transfer.device_id == device.id, Transfer.status.in_(["pending", "running"]))):
            if t.direction == "receive" and t.kind != "file":
                t.status = "failed"
            else:
                transfers.append(transfer_view(t))
        d.commit()
        updates = []
        for j in d.scalars(select(UpdateJob).where(UpdateJob.device_id == device.id, UpdateJob.status == "pending")):
            r = d.get(Release, j.release_id)
            updates.append(dict(id=j.id, manifest=r.manifest, signature=r.signature))
        return {"transfers": transfers, "updates": updates}

    @app.get("/api/v1/agents/updates/{jid}/package")
    def update_package(jid: str, device=Depends(agent), d=Depends(db)):
        j = d.get(UpdateJob, jid)
        if not j or j.device_id != device.id:
            raise HTTPException(404, "Không tìm thấy job")
        r = d.get(Release, j.release_id)
        return FileResponse(settings.data_dir / "releases" / r.manifest["sha256"])

    @app.post("/api/v1/agents/updates/{jid}/result")
    def update_result(jid: str, body: Result, device=Depends(agent), d=Depends(db)):
        j = d.get(UpdateJob, jid)
        if not j or j.device_id != device.id:
            raise HTTPException(404, "Không tìm thấy job")
        if body.status not in ("staged", "completed", "failed", "rolled_back"):
            raise HTTPException(400, "Status không hợp lệ")
        j.status, j.error = body.status, body.error
        d.commit()
        return {"ok": True}

