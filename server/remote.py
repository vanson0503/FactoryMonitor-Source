import asyncio
import json
import secrets
import time
from datetime import timedelta
from urllib.parse import urlsplit
from uuid import uuid4
from fastapi import Depends, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pathlib import Path
from pydantic import BaseModel
from sqlalchemy import select
from .database import Device, RemoteSession, now
from .security import digest
from .dashboard_access import dashboard_allowed
from shared.remote import REMOTE_ERRORS, validate_event

MAX_FRAME = 2 * 1024 * 1024


class RemoteRequest(BaseModel):
    mode: str = "view"


def same_origin(ws):
    origin = urlsplit(ws.headers.get("origin", ""))
    expected = "https" if ws.url.scheme == "wss" else "http"
    return origin.scheme == expected and origin.netloc == ws.headers.get("host")


class Broker:
    def __init__(self):
        self.peers = {}
        self.locks = {}

    def has(self, sid, role):
        return (sid, role) in self.peers

    def add(self, sid, role, ws):
        key = (sid, role)
        if key in self.peers:
            return False
        self.peers[key] = ws
        self.locks[key] = asyncio.Lock()
        return True

    def remove(self, sid, role, ws):
        key = (sid, role)
        if self.peers.get(key) is ws:
            self.peers.pop(key, None)
            self.locks.pop(key, None)

    async def send(self, sid, role, value, binary=False):
        key = (sid, role)
        ws, lock = self.peers.get(key), self.locks.get(key)
        if not ws or not lock:
            return
        try:
            async with lock:
                if binary:
                    await asyncio.wait_for(ws.send_bytes(value), 2)
                else:
                    await asyncio.wait_for(ws.send_json(value), 2)
        except (RuntimeError, TimeoutError, WebSocketDisconnect):
            pass

    async def close(self, sid):
        for role in ("browser", "device"):
            key = (sid, role)
            ws, lock = self.peers.get(key), self.locks.get(key)
            if ws and lock:
                try:
                    async with lock:
                        await asyncio.wait_for(ws.close(code=1000), 2)
                except (RuntimeError, TimeoutError, WebSocketDisconnect):
                    pass


def install_remote(app, settings, db, user, admin, agent, get_device, sessions):
    broker = Broker()
    app.state.remote_broker = broker
    templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

    def valid_session(d, sid):
        s = d.get(RemoteSession, sid)
        if not s or s.status not in ("requested", "active") or not s.expires_at or s.expires_at <= now():
            return None
        device = d.get(Device, s.device_id)
        if not device or device.locked or device.revoked or not device.remote_enabled:
            return None
        if s.status == "requested" and (now() - s.created_at).total_seconds() > settings.remote_request_seconds:
            return None
        return s

    def remote_device(d, authorization):
        token = authorization[7:] if authorization.startswith("Bearer ") else ""
        if not token:
            return None
        device = d.scalar(select(Device).where(Device.remote_credential_hash == digest(token)))
        return device if device and device.remote_enabled and not device.locked and not device.revoked else None

    from .automation import install_automation
    install_automation(app, settings, db, admin, remote_device, get_device)

    @app.post("/api/v1/agents/remote-credential")
    def provision(device=Depends(agent), d=Depends(db)):
        token = secrets.token_urlsafe(48)
        device.remote_credential_hash = digest(token)
        device.remote_enabled = True
        d.commit()
        return {"credential": token}

    @app.get("/api/v1/remote/requests")
    def requests(authorization: str = Header(default=""), d=Depends(db)):
        device = remote_device(d, authorization)
        if not device:
            raise HTTPException(401, "Remote credential không hợp lệ")
        rows = d.scalars(select(RemoteSession).where(RemoteSession.device_id == device.id,
                                                      RemoteSession.status == "requested"))
        return [{"id": s.id, "mode": s.mode} for s in rows if valid_session(d, s.id)]

    @app.post("/api/v1/devices/{device_id}/remote-sessions")
    def start(device_id: int, body: RemoteRequest | None = None, account=Depends(admin), d=Depends(db)):
        device = get_device(d, device_id)
        if device.locked or device.revoked or not device.remote_enabled or not device.remote_credential_hash:
            raise HTTPException(403, "Remote chưa được bật cho thiết bị")
        mode = body.mode if body else "view"
        if mode not in ("view", "control"):
            raise HTTPException(400, "Chế độ remote không hợp lệ")
        d.execute(select(Device).where(Device.id == device_id).with_for_update()).scalar_one()
        existing = d.scalars(select(RemoteSession).where(RemoteSession.device_id == device_id,
                            RemoteSession.status.in_(["requested", "active"]))).all()
        for s in existing:
            if valid_session(d, s.id):
                raise HTTPException(409, "Thiết bị đã có phiên remote")
            s.status, s.ended_at = "expired", now()
        s = RemoteSession(id=str(uuid4()), device_id=device_id, actor=account.username, mode=mode,
                          expires_at=now() + timedelta(seconds=settings.remote_session_seconds))
        d.add(s)
        d.commit()
        return {"id": s.id, "status": s.status, "url": "/remote/" + s.id}

    @app.get("/api/v1/remote-sessions")
    def listing(account=Depends(user), d=Depends(db)):
        rows = d.scalars(select(RemoteSession).order_by(RemoteSession.created_at.desc()).limit(200)).all()
        result = []
        for s in rows:
            if s.status in ("requested", "active") and not valid_session(d, s.id):
                s.status, s.ended_at = "expired", now()
            result.append(dict(id=s.id, device_id=s.device_id, actor=s.actor, status=s.status, mode=s.mode))
        d.commit()
        return result

    @app.post("/api/v1/remote-sessions/{sid}/end")
    async def end(sid: str, account=Depends(admin), d=Depends(db)):
        s = d.get(RemoteSession, sid)
        if not s:
            raise HTTPException(404, "Không tìm thấy phiên")
        if s.status not in ("ended", "expired"):
            s.status, s.ended_at = "ended", now()
            d.commit()
        await broker.close(sid)
        return {"ok": True}

    @app.get("/remote/{sid}", response_class=HTMLResponse)
    def viewer(sid: str, request: Request, d=Depends(db)):
        if not valid_session(d, sid):
            raise HTTPException(404, "Phiên đã kết thúc hoặc hết hạn")
        return templates.TemplateResponse(request=request, name="remote.html", context={
            "sid": sid, "embedded": request.query_params.get("embedded") == "1"})

    async def relay(ws, sid, role):
        if role == "browser" and not same_origin(ws):
            await ws.close(code=4403)
            return
        auth = ws.headers.get("authorization", "")
        with sessions() as d:
            s = valid_session(d, sid)
            if not s:
                await ws.close(code=4404)
                return
            if role == "device":
                device = remote_device(d, auth)
                if not device or device.id != s.device_id or not broker.has(sid, "browser"):
                    await ws.close(code=4403)
                    return
            if not broker.add(sid, role, ws):
                await ws.close(code=4409)
                return
            mode = s.mode
            if role == "device":
                s.status, s.connected_at = "active", now()
                d.commit()
        peer = "device" if role == "browser" else "browser"
        try:
            await ws.accept()
            await broker.send(sid, role, {"type": "status", "status": "active" if role == "device" else
                                          ("active" if broker.has(sid, "device") else "requested"), "mode": mode})
            if role == "device":
                await broker.send(sid, "browser", {"type": "status", "status": "active", "mode": mode})
            last_check, window, count = 0.0, time.monotonic(), 0
            while True:
                current = time.monotonic()
                if current - last_check >= 2:
                    if role == "browser" and not await asyncio.to_thread(
                            dashboard_allowed, ws.client.host if ws.client else "", sessions, settings):
                        await ws.close(code=4403)
                        break
                    with sessions() as d:
                        s = valid_session(d, sid)
                        if not s or (role == "device" and not remote_device(d, auth)):
                            break
                    last_check = current
                try:
                    packet = await asyncio.wait_for(ws.receive(), 2)
                except TimeoutError:
                    continue
                if packet["type"] == "websocket.disconnect":
                    break
                if current - window >= 1:
                    window, count = current, 0
                count += 1
                if role == "device":
                    frame = packet.get("bytes")
                    if count <= 12 and frame and len(frame) <= MAX_FRAME and frame.startswith(b"\xff\xd8"):
                        await broker.send(sid, peer, frame, binary=True)
                    raw = packet.get("text")
                    if raw and len(raw) <= 1024:
                        try:
                            message = json.loads(raw)
                            code = message.get("code") if isinstance(message, dict) else None
                            if message.get("type") == "error" and code in REMOTE_ERRORS:
                                await broker.send(sid, "browser", {"type": "error", "message": REMOTE_ERRORS[code]})
                                break
                        except (ValueError, TypeError, AttributeError):
                            pass
                elif mode == "control":
                    raw = packet.get("text")
                    if count > 120 or not raw or len(raw) > 1024:
                        continue
                    try:
                        event = validate_event(json.loads(raw))
                    except (ValueError, TypeError):
                        continue
                    if event:
                        await broker.send(sid, "device", {"type": "input", "event": event})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            broker.remove(sid, role, ws)
            with sessions() as d:
                s = d.get(RemoteSession, sid)
                if s and s.status in ("requested", "active"):
                    s.status, s.ended_at = "ended", now()
                    d.commit()
            await broker.close(sid)

    @app.websocket("/ws/remote/{sid}/browser")
    async def browser(ws: WebSocket, sid: str):
        await relay(ws, sid, "browser")

    @app.websocket("/ws/remote/{sid}/device")
    async def desktop(ws: WebSocket, sid: str):
        await relay(ws, sid, "device")
