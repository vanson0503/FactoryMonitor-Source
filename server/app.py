import hmac
import logging
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from shared.protocol import Heartbeat, Registration, normalize_name
from .config import Settings
from .database import Base, DashboardPolicy, Device, Metric, Release, RemoteSession, Transfer, UpdateJob, database, now
from .dashboard_access import DashboardAccessMiddleware, is_admin_address
from .security import digest
from .operations import install_operations
from .remote import install_remote
from .file_browser import install_file_browser
from .client_runtime import install_client_runtime

HERE = Path(__file__).parent
log = logging.getLogger("factorymonitor.server")



class DevicePatch(BaseModel):
    name: str | None = None
    locked: bool | None = None
    revoked: bool | None = None
    remote_enabled: bool | None = None


class DashboardAccessUpdate(BaseModel):
    allow_workstations: bool


def create_app(settings=None, create_tables=False):
    settings = settings or Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    if settings.database_url.startswith("sqlite:///") and ":memory:" not in settings.database_url:
        Path(settings.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    engine, sessions = database(settings.database_url)
    if create_tables:
        Base.metadata.create_all(engine)
    app = FastAPI(title="FactoryMonitor", version="1.0.0")
    app.add_middleware(DashboardAccessMiddleware, sessions=sessions, settings=settings)
    if settings.allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=[h.strip() for h in settings.allowed_hosts.split(",")])
    app.state.sessions, app.state.settings, app.state.engine = sessions, settings, engine
    app.mount("/static", StaticFiles(directory=HERE / "static", check_dir=False), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")

    @app.middleware("http")
    async def same_origin(request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "Yêu cầu khác nguồn bị từ chối"}, status_code=403)
            if origin:
                parsed = urlsplit(origin)
                if parsed.scheme != request.url.scheme or parsed.netloc != request.headers.get("host"):
                    return JSONResponse({"detail": "Yêu cầu khác nguồn bị từ chối"}, status_code=403)
        return await call_next(request)

    def db():
        with sessions() as session:
            yield session

    def get_device(d, device_id):
        device = d.get(Device, device_id)
        if not device:
            raise HTTPException(404, "Không tìm thấy thiết bị")
        return device

    def user():
        return SimpleNamespace(username="operator")

    def admin(account=Depends(user)):
        return account

    def dashboard_policy_view(policy, request):
        host = request.client.host if request.client else ""
        return {"allow_workstations": policy is None or policy.allow_workstations,
                "current_client_can_access_when_disabled": is_admin_address(host, settings)}

    @app.get("/api/v1/settings/dashboard-access")
    def get_dashboard_access(request: Request, account=Depends(admin), d=Depends(db)):
        return dashboard_policy_view(d.get(DashboardPolicy, 1), request)

    @app.put("/api/v1/settings/dashboard-access")
    def update_dashboard_access(body: DashboardAccessUpdate, request: Request, account=Depends(admin), d=Depends(db)):
        policy = d.get(DashboardPolicy, 1)
        if policy is None:
            policy = DashboardPolicy(id=1, allow_workstations=body.allow_workstations)
            d.add(policy)
        else:
            policy.allow_workstations = body.allow_workstations
        d.commit()
        return dashboard_policy_view(policy, request)

    def agent(authorization: str = Header(default=""), d=Depends(db)):
        token = authorization[7:] if authorization.startswith("Bearer ") else ""
        device = d.scalar(select(Device).where(Device.credential_hash == digest(token))) if token else None
        if not device or device.locked or device.revoked:
            raise HTTPException(401, "Credential không hợp lệ hoặc thiết bị bị khóa")
        return device

    def view_device(device, d):
        from packaging.version import Version, InvalidVersion
        update_needed = False
        if device.agent_platform and device.agent_version:
            try:
                current = Version(device.agent_version)
                releases = list(d.scalars(select(Release).where(Release.platform == device.agent_platform)))
                if releases:
                    latest = max(releases, key=lambda r: (Version(r.version), r.id))
                    update_needed = Version(latest.version) != current
            except InvalidVersion:
                pass
        metric = d.scalar(select(Metric).where(Metric.device_id == device.id).order_by(Metric.id.desc()).limit(1))
        online = bool(device.last_seen and (now() - device.last_seen).total_seconds() <= settings.device_timeout)
        return dict(id=device.id, uuid=device.uuid, name=device.name, hostname=device.hostname,
                    ip=device.ip, os=device.os, python_version=device.python_version,
                    agent_version=device.agent_version, locked=device.locked, revoked=device.revoked,
                    agent_platform=device.agent_platform, update_needed=update_needed,
                    remote_enabled=device.remote_enabled,
                    online=online and not device.locked and not device.revoked,
                    last_seen=device.last_seen.isoformat() + "Z" if device.last_seen else None,
                    cpu=metric.cpu if metric else None, ram=metric.ram if metric else None,
                    disk=metric.disk if metric else None)

    def transfer_view(t):
        return dict(id=t.id, device_id=t.device_id, direction=t.direction, path=t.path,
                    kind=t.kind, size=t.size, checksum=t.checksum, offset=t.offset, status=t.status)

    def transfer_path(t):
        return settings.data_dir / "transfers" / t.id

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request):
        asset_version = max((HERE / "static" / name).stat().st_mtime_ns for name in
                            ("app.js", "automation.js", "style.css", "automation.css"))
        response = templates.TemplateResponse(request=request, name="index.html",
                                              context={"asset_version": asset_version})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/bootstrap/ca.pem")
    def bootstrap_ca():
        path = Path(settings.tls_certificate) if settings.tls_certificate else None
        if not path or not path.is_file():
            raise HTTPException(404, "Chưa cấu hình chứng thư")
        return FileResponse(path, media_type="application/x-pem-file")

    @app.get("/bootstrap/release-public.pem")
    def bootstrap_release_key():
        path = Path(settings.release_public_key) if settings.release_public_key else None
        if not path or not path.is_file():
            raise HTTPException(404, "Chưa cấu hình khóa release")
        return FileResponse(path, media_type="application/x-pem-file")

    def check_enrollment(token):
        if not settings.enrollment_token or not hmac.compare_digest(token, settings.enrollment_token):
            raise HTTPException(403, "Mã cấp phép không hợp lệ")

    @app.post("/api/v1/agents/name-check")
    def name_check(body: Registration, x_enrollment_token: str = Header(default=""), d=Depends(db)):
        check_enrollment(x_enrollment_token)
        found = d.scalar(select(Device).where(Device.name_key == body.device_name.lower()))
        return {"available": found is None or found.uuid == str(body.device_uuid)}

    @app.post("/api/v1/agents/register")
    def register(body: Registration, x_enrollment_token: str = Header(default=""), d=Depends(db)):
        check_enrollment(x_enrollment_token)
        existing = d.scalar(select(Device).where(Device.uuid == str(body.device_uuid)))
        if existing:
            if existing.revoked or existing.locked or not hmac.compare_digest(existing.credential_hash, digest(body.credential)):
                raise HTTPException(403, "Không thể đăng ký lại thiết bị")
            return {"id": existing.id, "name": existing.name}
        device = Device(uuid=str(body.device_uuid), name=body.device_name,
                        name_key=body.device_name.lower(), credential_hash=digest(body.credential))
        d.add(device)
        try:
            d.flush()
            d.commit()
        except IntegrityError:
            d.rollback()
            raise HTTPException(409, "Tên hoặc UUID đã tồn tại")
        return {"id": device.id, "name": device.name}

    @app.post("/api/v1/agents/heartbeat")
    def heartbeat(body: Heartbeat, request: Request, device=Depends(agent), d=Depends(db)):
        device.hostname, device.os = body.hostname, body.os
        device.python_version, device.agent_version = body.python_version, body.agent_version
        device.agent_platform = body.agent_platform
        device.ip = request.client.host if request.client else ""
        device.last_seen = now()
        d.add(Metric(device_id=device.id, cpu=body.cpu, ram=body.ram, disk=body.disk, ip=device.ip))
        d.commit()
        return {"name": device.name, "interval": settings.heartbeat_interval}

    @app.get("/api/v1/devices")
    def devices(account=Depends(user), d=Depends(db)):
        return [view_device(x, d) for x in d.scalars(select(Device).order_by(Device.name))]

    @app.get("/api/v1/devices/{device_id}")
    def device_detail(device_id: int, account=Depends(user), d=Depends(db)):
        return view_device(get_device(d, device_id), d)

    @app.patch("/api/v1/devices/{device_id}")
    def patch_device(device_id: int, body: DevicePatch, account=Depends(admin), d=Depends(db)):
        device = get_device(d, device_id)
        if body.name is not None:
            try:
                device.name = normalize_name(body.name)
            except ValueError as exc:
                raise HTTPException(400, str(exc))
            device.name_key = device.name.lower()
        if body.locked is not None:
            device.locked = body.locked
        if body.revoked is not None:
            if device.revoked and not body.revoked:
                raise HTTPException(409, "Credential đã thu hồi; cần cấp phát thiết bị mới")
            device.revoked = body.revoked
        if body.remote_enabled is not None:
            if body.remote_enabled and not device.remote_credential_hash:
                raise HTTPException(409, "Cần cấp credential remote tại máy trạm trước")
            device.remote_enabled = body.remote_enabled
        try:
            d.commit()
        except IntegrityError:
            d.rollback()
            raise HTTPException(409, "Tên đã tồn tại")
        return view_device(device, d)

    @app.delete("/api/v1/devices/{device_id}")
    async def delete_device(device_id: int, account=Depends(admin), d=Depends(db)):
        device = get_device(d, device_id)
        remote_ids = list(d.scalars(select(RemoteSession.id).where(RemoteSession.device_id == device_id)))
        transfer_ids = list(d.scalars(select(Transfer.id).where(Transfer.device_id == device_id)))
        app.state.clear_device_automation(device_id)
        for model in (Metric, Transfer, UpdateJob, RemoteSession):
            d.execute(delete(model).where(model.device_id == device_id))
        d.delete(device)
        d.commit()
        app.state.clear_device_browse(device_id)
        for sid in remote_ids:
            await app.state.remote_broker.close(sid)
        for tid in transfer_ids:
            try:
                transfer_path(SimpleNamespace(id=tid)).unlink(missing_ok=True)
            except OSError as exc:
                log.warning("Không xóa được file truyền tạm %s: %s", tid, exc)
        return {"ok": True}

    @app.get("/api/v1/devices/{device_id}/metrics")
    def metrics(device_id: int, account=Depends(user), d=Depends(db)):
        get_device(d, device_id)
        rows = d.scalars(select(Metric).where(Metric.device_id == device_id).order_by(Metric.id.desc()).limit(360))
        return [dict(cpu=x.cpu, ram=x.ram, disk=x.disk, at=x.created_at.isoformat() + "Z") for x in rows]

    # Additional routes are installed here.
    install_operations(app, settings, db, user, admin, agent, get_device, transfer_view, transfer_path)
    install_file_browser(app, settings, db, user, admin, agent, get_device)
    install_remote(app, settings, db, user, admin, agent, get_device, sessions)
    install_client_runtime(app, settings, agent)
    return app


app = create_app()
