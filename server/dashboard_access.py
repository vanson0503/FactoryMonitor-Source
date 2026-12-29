"""Dashboard access policy. Agent endpoints remain authenticated separately."""
import ipaddress

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from .database import DashboardPolicy


def is_admin_address(host, settings):
    try:
        address = ipaddress.ip_address(host or "")
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        if address.is_loopback:
            return True
        for entry in settings.dashboard_admin_ips.split(","):
            try:
                if entry.strip() and address in ipaddress.ip_network(entry.strip(), strict=False):
                    return True
            except ValueError:
                continue
    except ValueError:
        pass
    return False


def workstation_access_enabled(sessions):
    with sessions() as db:
        policy = db.get(DashboardPolicy, 1)
        return policy is None or policy.allow_workstations


def dashboard_allowed(host, sessions, settings):
    return is_admin_address(host, settings) or workstation_access_enabled(sessions)


class DashboardAccessMiddleware:
    def __init__(self, app, sessions, settings):
        self.app, self.sessions, self.settings = app, sessions, settings

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        agent_route = (path.startswith("/api/v1/agents/") or path.startswith("/bootstrap/")
                       or (path == "/api/v1/remote/requests" and scope.get("method") == "GET")
                       or path == "/health" or (path.startswith("/ws/remote/") and path.endswith("/device")))
        if not agent_route:
            client = scope.get("client")
            host = client[0] if client else ""
            if not await run_in_threadpool(dashboard_allowed, host, self.sessions, self.settings):
                if scope["type"] == "websocket":
                    return await send({"type": "websocket.close", "code": 4403})
                response = JSONResponse({"detail": "Dashboard không cho phép truy cập từ máy này"}, status_code=403)
                return await response(scope, receive, send)
        return await self.app(scope, receive, send)
