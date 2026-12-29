from datetime import timedelta
from uuid import uuid4
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from server.database import Device, now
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
    assert api.patch(f"{PREFIX}/devices/{device_id}", json={"locked": True}, headers=admin).status_code == 200
    assert api.get(f"{PREFIX}/devices/{device_id}", headers=admin).json()["locked"]


def test_dashboard_without_login_and_cross_origin_protection(api):
    device_id = register(api, registration()).json()["id"]
    assert api.get(PREFIX + "/devices").status_code == 200
    assert api.patch(f"{PREFIX}/devices/{device_id}", json={"locked": True},
                     headers={"Origin": "https://other.example"}).status_code == 403
    assert api.patch(f"{PREFIX}/devices/{device_id}", json={"locked": True}).status_code == 200
    assert api.post(PREFIX + "/login").status_code == 404


def test_audit_is_not_stored(api, app):
    assert "audit" not in inspect(app.state.engine).get_table_names()
    assert api.get(PREFIX + "/audit").status_code == 404


@pytest.mark.parametrize("name", ["", " ", "a/b", "a b", "_abc", "a" * 64, "máy"])
def test_invalid_names(name):
    with pytest.raises(ValueError):
        normalize_name(name)
