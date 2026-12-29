import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from test_core import beat, register, registration


def test_dashboard_access_policy_keeps_agent_connections_available(app):
    app.state.settings.dashboard_admin_ips = "192.168.1.10"
    admin = TestClient(app, client=("192.168.1.10", 1234))
    workstation = TestClient(app, client=("192.168.1.50", 1234))
    assert workstation.get("/").status_code == 200
    policy = workstation.get("/api/v1/settings/dashboard-access").json()
    assert policy["allow_workstations"] and not policy["current_client_can_access_when_disabled"]
    assert admin.put("/api/v1/settings/dashboard-access", json={"allow_workstations": False}).status_code == 200
    assert workstation.get("/").status_code == 403
    assert workstation.get("/api/v1/devices").status_code == 403
    assert workstation.put("/api/v1/settings/dashboard-access", json={"allow_workstations": True}).status_code == 403
    with pytest.raises(WebSocketDisconnect):
        with workstation.websocket_connect("/ws/remote/example/browser"):
            pass
    assert workstation.get("/health").status_code == 200
    assert workstation.get("/api/v1/agents/jobs").status_code == 401
    assert workstation.get("/api/v1/remote/requests").status_code == 401
    body = registration()
    assert register(workstation, body).status_code == 200
    credential = {"Authorization": "Bearer " + body["credential"]}
    assert workstation.post("/api/v1/agents/heartbeat", json=beat(), headers=credential).status_code == 200
    assert workstation.get("/api/v1/agents/jobs", headers=credential).status_code == 200
    remote = workstation.post("/api/v1/agents/remote-credential", headers=credential).json()["credential"]
    assert workstation.get("/api/v1/remote/requests", headers={"Authorization": "Bearer " + remote}).status_code == 200
    assert admin.get("/").status_code == 200
    assert admin.put("/api/v1/settings/dashboard-access", json={"allow_workstations": True}).status_code == 200
    assert workstation.get("/").status_code == 200


def test_dashboard_policy_persists_and_loopback_can_recover(app):
    local = TestClient(app, client=("127.0.0.1", 1234))
    remote = TestClient(app, client=("192.168.1.20", 1234))
    local.put("/api/v1/settings/dashboard-access", json={"allow_workstations": False}).raise_for_status()
    with app.state.sessions() as db:
        from server.database import DashboardPolicy
        assert db.get(DashboardPolicy, 1).allow_workstations is False
    assert remote.get("/").status_code == 403
    assert local.put("/api/v1/settings/dashboard-access", json={"allow_workstations": True}).status_code == 200
