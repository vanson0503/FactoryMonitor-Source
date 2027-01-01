from datetime import timedelta
from uuid import uuid4
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from server.database import Device, Release, RemoteSession, Transfer, UpdateJob, now
from shared.protocol import normalize_name
import pytest

PREFIX = "/api/v1"
ENROLL = {"X-Enrollment-Token": "enrollment-test"}


def registration(name="LINE1-PC-01"):
    return dict(device_uuid=str(uuid4()), device_name=name, credential=str(uuid4()) + str(uuid4()))


def register(api, body):
    return api.post(PREFIX + "/agents/register", json=body, headers=ENROLL)


def beat():
    return dict(hostname="host", reported_ip="192.168.1.4", os="Windows", python_version="3.13",
                agent_version="1.0.0", cpu=21, ram=45, disk=70)


def test_registration_identity_and_conflicts(api):
    body = registration()
    assert api.post(PREFIX + "/agents/register", json=body).status_code == 403
    assert api.post(PREFIX + "/agents/name-check", json=body, headers=ENROLL).json()["available"]
    first = register(api, body)
    assert first.status_code == 200
    assert register(api, body).json()["id"] == first.json()["id"]
    assert register(api, registration("line1-pc-01")).status_code == 409
    assert not api.post(PREFIX + "/agents/name-check", json=registration(), headers=ENROLL).json()["available"]
    assert register(api, {**body, "credential": "x" * 40}).status_code == 403
    assert register(api, registration("bad/name")).status_code == 422


def test_cloned_agent_uses_same_server_record(api):
    body = registration()
    device_id = register(api, body).json()["id"]
    auth = {"Authorization": "Bearer " + body["credential"]}
    for hostname in ("original-pc", "cloned-pc"):
        assert api.post(PREFIX + "/agents/heartbeat", json={**beat(), "hostname": hostname}, headers=auth).status_code == 200
    devices = api.get(PREFIX + "/devices").json()
    assert len(devices) == 1
    assert devices[0]["id"] == device_id
    assert devices[0]["hostname"] == "cloned-pc"


def test_delete_device_removes_registration_and_jobs(api, app):
    body = registration()
    device_id = register(api, body).json()["id"]
    auth = {"Authorization": "Bearer " + body["credential"]}
    api.post(PREFIX + "/agents/heartbeat", json=beat(), headers=auth).raise_for_status()
    task = api.post(PREFIX + "/automation", json={"name": "Test", "steps": [
        {"op": "wait", "app": "/usr/bin/example", "title": "Example"}]}).json()["id"]
    api.post(f"{PREFIX}/automation/{task}/run", json={"devices": [device_id]}).raise_for_status()
    with app.state.sessions() as d:
        release = Release(version="2.0.0", platform="linux-x86_64-py312", manifest={}, signature="test")
        d.add(release)
        d.flush()
        d.add(UpdateJob(id="update-1", device_id=device_id, release_id=release.id, status="pending"))
        d.add(Transfer(id="transfer-1", device_id=device_id, direction="send", path="/tmp/example"))
        d.add(RemoteSession(id="remote-1", device_id=device_id, actor="operator", status="requested", mode="control"))
        d.commit()
    stored = app.state.settings.data_dir / "transfers" / "transfer-1"
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b"temporary")
    received = app.state.settings.data_dir / "files" / f"Received/device-{device_id}/keep.txt"
    received.parent.mkdir(parents=True)
    received.write_text("keep")
    assert api.patch(f"{PREFIX}/devices/{device_id}", json={"revoked": True}).status_code == 200
    assert api.delete(f"{PREFIX}/devices/{device_id}").json() == {"ok": True}
    assert api.get(f"{PREFIX}/devices/{device_id}").status_code == 404
    assert api.post(PREFIX + "/agents/heartbeat", json=beat(), headers=auth).status_code == 401
    assert api.get(PREFIX + "/automation").json()["runs"] == []
    assert not stored.exists()
    assert received.read_text() == "keep"
    with app.state.sessions() as d:
        assert d.query(Transfer).count() == 0
        assert d.query(UpdateJob).count() == 0
        assert d.query(RemoteSession).count() == 0
    assert api.delete(f"{PREFIX}/devices/{device_id}").status_code == 404
    replacement_body = registration(body["device_name"])
    replacement = register(api, replacement_body)
    assert replacement.status_code == 200
    assert api.get(PREFIX + "/devices").json()[0]["uuid"] == replacement_body["device_uuid"]
    assert api.post(PREFIX + "/agents/heartbeat", json=beat(), headers=auth).status_code == 401


def test_monitoring_rename_timeout_and_revocation(api, app, admin):
    body = registration()
    device_id = register(api, body).json()["id"]
    headers = {"Authorization": "Bearer " + body["credential"]}
    assert api.post(PREFIX + "/agents/heartbeat", json=beat()).status_code == 401
    assert api.post(PREFIX + "/agents/heartbeat", json=beat(), headers=headers).status_code == 200
    row = api.get(PREFIX + "/devices", headers=admin).json()[0]
    assert row["online"] and row["cpu"] == 21
    assert api.patch(f"{PREFIX}/devices/{device_id}", json={"name": "NEW-NAME"}, headers=admin).json()["uuid"] == body["device_uuid"]
    assert len(api.get(f"{PREFIX}/devices/{device_id}/metrics", headers=admin).json()) == 1
    with app.state.sessions() as d:
        d.get(Device, device_id).last_seen = now() - timedelta(seconds=41)
        d.commit()
    assert not api.get(f"{PREFIX}/devices/{device_id}", headers=admin).json()["online"]
    api.patch(f"{PREFIX}/devices/{device_id}", json={"revoked": True}, headers=admin)
    assert api.post(PREFIX + "/agents/heartbeat", json=beat(), headers=headers).status_code == 401
    assert register(api, body).status_code == 403


def test_roles_csrf_and_logout(api, admin):
    device_id = register(api, registration()).json()["id"]
    assert api.patch(f"{PREFIX}/devices/{device_id}", json={"locked": True}, headers=admin).status_code == 422
    assert "locked" not in api.get(f"{PREFIX}/devices/{device_id}", headers=admin).json()


def test_dashboard_without_login_and_cross_origin_protection(api):
    device_id = register(api, registration()).json()["id"]
    dashboard = api.get("/")
    assert dashboard.status_code == 200
    assert dashboard.headers["cache-control"] == "no-store"
    assert '/static/app.js?v=' in dashboard.text
    assert api.get(PREFIX + "/devices").status_code == 200
    assert api.patch(f"{PREFIX}/devices/{device_id}", json={"locked": True},
                     headers={"Origin": "https://other.example"}).status_code == 403
    assert api.patch(f"{PREFIX}/devices/{device_id}", json={"locked": True}).status_code == 422
    assert api.post(PREFIX + "/login").status_code == 404


def test_audit_is_not_stored(api, app):
    assert "audit" not in inspect(app.state.engine).get_table_names()
    assert api.get(PREFIX + "/audit").status_code == 404


@pytest.mark.parametrize("name", ["", " ", "a/b", "a b", "_abc", "a" * 64, "máy"])
def test_invalid_names(name):
    with pytest.raises(ValueError):
        normalize_name(name)
