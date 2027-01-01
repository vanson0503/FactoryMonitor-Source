import base64
import hashlib
import io
import json
import os
import shutil
import zipfile
from pathlib import Path
from types import SimpleNamespace
from fastapi.testclient import TestClient
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from client.files import list_machine_directory, machine_target, safe_target
from client.main import browse_once, run_once
from client.updater import platform_tag, stage_update, verify
from server.operations import canonical
from test_core import PREFIX, register, registration, beat
import pytest


def agent_for(app, api):
    body = registration()
    device = register(api, body).json()
    return device["id"], TestClient(app, headers={"Authorization": "Bearer " + body["credential"]})


def test_two_way_transfer_end_to_end(app, api, admin, tmp_path, monkeypatch):
    device_id, agent = agent_for(app, api)
    root = tmp_path / "allowed"
    root.mkdir()
    cfg = SimpleNamespace(allowed_root=str(root))
    monkeypatch.setattr("client.main.system_info", beat)
    payload = b"abc123" * 250000
    response = api.post(PREFIX + "/transfers/send", headers=admin,
        data={"device_id": str(device_id), "path": "in/data.bin"},
        files={"file": ("data.bin", payload)})
    assert response.status_code == 200, response.text
    sent_id = response.json()["id"]
    assert run_once(agent, cfg)[0] == 0
    assert (root / "in/data.bin").read_bytes() == payload
    response = api.post(PREFIX + "/transfers/receive", headers=admin,
                         json={"device_id": device_id, "path": "in/data.bin"})
    recv_id = response.json()["id"]
    run_once(agent, cfg)
    transfers = {x["id"]: x for x in api.get(PREFIX + "/transfers", headers=admin).json()}
    assert transfers[sent_id]["status"] == transfers[recv_id]["status"] == "completed"
    assert api.get(PREFIX + f"/transfers/{recv_id}/download", headers=admin).content == payload


def test_browse_machine_tree_and_receive_file_only(app, api, tmp_path, monkeypatch):
    device_id, agent = agent_for(app, api)
    source = tmp_path / "machine-folder"
    (source / "nested").mkdir(parents=True)
    (source / "nested" / "report.txt").write_text("factory report", encoding="utf-8")
    (source / "empty").mkdir()
    virtual = source.as_posix()
    monkeypatch.setenv("FM_DATA_DIR", str(tmp_path / "agent-data"))
    monkeypatch.setattr("client.main.system_info", beat)
    agent.post(PREFIX + "/agents/heartbeat", json=beat()).raise_for_status()
    roots = list_machine_directory("")
    assert roots["entries"] and all(row["kind"] == "directory" for row in roots["entries"])
    job = api.post(PREFIX + f"/devices/{device_id}/browse", json={"path": virtual})
    assert job.status_code == 200, job.text
    browse_once(agent)
    listing = api.get(PREFIX + "/browse/" + job.json()["id"]).json()
    assert listing["status"] == "completed"
    assert {row["name"] for row in listing["entries"]} == {"nested", "empty"}
    rejected = api.post(PREFIX + "/transfers/receive", json={"device_id": device_id,
                        "path": virtual, "kind": "directory"})
    assert rejected.status_code == 400
    transfer = api.post(PREFIX + "/transfers/receive", json={"device_id": device_id,
                        "path": virtual + "/nested/report.txt", "kind": "file"})
    assert transfer.status_code == 200, transfer.text
    run_once(agent, SimpleNamespace(allowed_root=str(tmp_path / "unused")))
    result = api.get(PREFIX + "/transfers/" + transfer.json()["id"] + "/download")
    assert result.status_code == 200
    assert "report.txt" in result.headers["content-disposition"]
    assert result.content == b"factory report"


def test_choose_server_file_and_machine_destination(app, api, tmp_path, monkeypatch):
    device_id, agent = agent_for(app, api)
    source_root = tmp_path / "server-files"
    (source_root / "exports").mkdir(parents=True)
    (source_root / "exports" / "data.txt").write_bytes(b"sent from server")
    app.state.settings.server_file_root = source_root
    listing = api.get(PREFIX + "/server-files", params={"path": "exports"}).json()
    assert listing["entries"][0]["path"] == "exports/data.txt"
    destination = tmp_path / "machine-destination"
    destination.mkdir()
    created = api.post(PREFIX + "/transfers/send-from-server", json={"device_id": device_id,
        "source_path": "exports/data.txt", "destination_dir": destination.as_posix()})
    assert created.status_code == 200, created.text
    monkeypatch.setattr("client.main.system_info", beat)
    run_once(agent, SimpleNamespace(allowed_root=str(tmp_path / "unused")))
    assert (destination / "data.txt").read_bytes() == b"sent from server"
    assert api.post(PREFIX + "/transfers/send-from-server", json={"device_id": device_id,
        "source_path": "../secret", "destination_dir": destination.as_posix()}).status_code == 400


def test_select_file_from_server_disk(app, api, tmp_path, monkeypatch):
    device_id, agent = agent_for(app, api)
    source = tmp_path / "outside-shared-folder"
    source.mkdir()
    (source / "report.txt").write_bytes(b"server disk file")
    (source / "private.key").write_bytes(b"secret")
    destination = tmp_path / "destination"
    destination.mkdir()
    roots = api.get(PREFIX + "/server-disks").json()["entries"]
    assert roots and all(item["kind"] == "directory" for item in roots)
    listing = api.get(PREFIX + "/server-disks", params={"path": source.as_posix()})
    assert listing.status_code == 200
    assert [item["name"] for item in listing.json()["entries"]] == ["report.txt"]
    assert api.get(PREFIX + "/server-disks", params={"path": (source / "private.key").as_posix()}).status_code == 403
    assert api.post(PREFIX + "/transfers/send-from-server", json={"device_id": device_id,
        "source_path": (source / "private.key").as_posix(), "destination_dir": destination.as_posix()}).status_code == 403
    created = api.post(PREFIX + "/transfers/send-from-server", json={"device_id": device_id,
        "source_path": (source / "report.txt").as_posix(), "destination_dir": destination.as_posix()})
    assert created.status_code == 200, created.text
    monkeypatch.setattr("client.main.system_info", beat)
    run_once(agent, SimpleNamespace(allowed_root=str(tmp_path / "unused")))
    assert (destination / "report.txt").read_bytes() == b"server disk file"


def test_resumable_receive_and_integrity(app, api, admin):
    device_id, agent = agent_for(app, api)
    tid = api.post(PREFIX + "/transfers/receive", headers=admin,
                   json={"device_id": device_id, "path": "file.bin"}).json()["id"]
    url = PREFIX + "/agents/transfers/" + tid
    assert agent.put(url + "/chunk?offset=0", content=b"abc").json()["offset"] == 3
    assert agent.put(url + "/chunk?offset=0", content=b"abc").status_code == 409
    assert agent.put(url + "/chunk?offset=3", content=b"def").json()["offset"] == 6
    assert agent.post(url + "/finish", json={"checksum": "bad"}).status_code == 400
    assert agent.post(url + "/finish", json={"checksum": hashlib.sha256(b"abcdef").hexdigest()}).status_code == 200
    assert api.get(PREFIX + f"/transfers/{tid}/download", headers=admin).content == b"abcdef"


def test_agent_resumes_both_directions(app, api, admin, tmp_path, monkeypatch):
    device_id, agent = agent_for(app, api)
    root = tmp_path / "allowed"
    root.mkdir()
    payload = b"resume" * 200000
    monkeypatch.setattr("client.main.system_info", beat)
    sent = api.post(PREFIX + "/transfers/send", headers=admin,
                    data={"device_id": str(device_id), "path": "file.bin"},
                    files={"file": ("file.bin", payload)}).json()
    (root / ("file.bin." + sent["id"] + ".part")).write_bytes(payload[:100])
    cfg = SimpleNamespace(allowed_root=str(root))
    run_once(agent, cfg)
    assert (root / "file.bin").read_bytes() == payload
    received = api.post(PREFIX + "/transfers/receive", headers=admin,
                        json={"device_id": device_id, "path": "file.bin"}).json()
    agent.put(PREFIX + "/agents/transfers/" + received["id"] + "/chunk?offset=0",
              content=payload[:100]).raise_for_status()
    run_once(agent, cfg)
    assert api.get(PREFIX + "/transfers/" + received["id"] + "/download",
                   headers=admin).content == payload


def test_transfer_permissions_and_paths(app, api, admin, tmp_path):
    first, agent = agent_for(app, api)
    body = registration("SECOND")
    second = register(api, body).json()["id"]
    other = TestClient(app, headers={"Authorization": "Bearer " + body["credential"]})
    assert api.post(PREFIX + "/transfers/receive", headers=admin,
                    json={"device_id": first, "path": "../secret"}).status_code == 400
    tid = api.post(PREFIX + "/transfers/receive", headers=admin,
                   json={"device_id": first, "path": "file"}).json()["id"]
    assert other.put(PREFIX + f"/agents/transfers/{tid}/chunk?offset=0", content=b"x").status_code == 404
    for path in ("../secret", "/etc/passwd", "C:/file", "a\\b", "a//b"):
        with pytest.raises(ValueError):
            safe_target(tmp_path, path)
    for path in ("C:/../Windows", "/../etc", "C://Windows", "D:/folder/.."):
        with pytest.raises(ValueError):
            machine_target(path)


def test_signed_release_and_staging(app, api, admin, tmp_path, monkeypatch):
    key = Ed25519PrivateKey.generate()
    pub = tmp_path / "public.pem"
    pub.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    app.state.settings.release_public_key = str(pub)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("client/main.py", "# candidate")
        z.writestr("client/version.py", 'VERSION = "2.0.0"')
        z.writestr("shared/protocol.py", 'VERSION = "2.0.0"')
    data = archive.getvalue()
    manifest = dict(version="2.0.0", platform=platform_tag(), size=len(data), sha256=hashlib.sha256(data).hexdigest())
    sig = base64.b64encode(key.sign(canonical(manifest))).decode()
    form = {"manifest": json.dumps(manifest), "signature": sig}
    bad = api.post(PREFIX + "/releases", headers=admin, data={**form, "signature": "AAAA"},
                   files={"file": ("agent.zip", data)})
    assert bad.status_code == 400
    r = api.post(PREFIX + "/releases", headers=admin, data=form, files={"file": ("agent.zip", data)})
    assert r.status_code == 200, r.text
    device_id, agent = agent_for(app, api)
    agent.post(PREFIX + "/agents/heartbeat", json={**beat(), "agent_platform": platform_tag()}).raise_for_status()
    assert api.get(PREFIX + f"/devices/{device_id}", headers=admin).json()["update_needed"]
    assert agent.get(PREFIX + "/agents/releases/latest").json()["version"] == "2.0.0"
    claim = agent.post(PREFIX + "/agents/updates/claim", json={"version": "1.0.0"})
    assert claim.status_code == 200 and claim.json()["update"]
    assert agent.post(PREFIX + "/agents/updates/claim", json={"version": "1.0.0"}).json()["job_id"] == claim.json()["job_id"]
    update = agent.get(PREFIX + "/agents/jobs").json()["updates"][0]
    job = update
    monkeypatch.setenv("FM_INSTALL_DIR", str(tmp_path / "install"))
    stage_update(agent, SimpleNamespace(public_key=str(pub)), update)
    pending = json.loads((tmp_path / "install/pending.json").read_text())
    assert pending["job"] == job["id"]
    assert (tmp_path / "install" / pending["release"] / "client/main.py").is_file()
    with pytest.raises(ValueError):
        verify(str(pub), {**manifest, "size": len(data) + 1}, sig)
    assert agent.post(PREFIX + "/agents/updates/" + job["id"] + "/result",
                      json={"status": "completed"}).status_code == 200
    assert agent.get(PREFIX + "/agents/jobs").json()["updates"] == []
    assert not agent.post(PREFIX + "/agents/updates/claim", json={"version": "2.0.0"}).json()["update"]
    assert api.post(PREFIX + "/updates", headers=admin,
                    json={"device_id": device_id, "release_id": r.json()["id"]}).status_code == 405


def test_local_client_is_published_only_after_button(app, api, tmp_path):
    source = tmp_path / "source"
    project = Path(__file__).resolve().parents[1]
    for folder in ("client", "shared"):
        shutil.copytree(project / folder, source / folder, ignore=shutil.ignore_patterns("__pycache__"))
    (source / "client/version.py").write_text('VERSION = "1.2.0"\n', encoding="utf-8")
    key = Ed25519PrivateKey.generate()
    private, public = tmp_path / "release.key", tmp_path / "release-public.pem"
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    public.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                     serialization.PublicFormat.SubjectPublicKeyInfo))
    app.state.settings.client_source_dir = source
    app.state.settings.release_signing_key = str(private)
    app.state.settings.release_public_key = str(public)
    device_id, agent = agent_for(app, api)
    agent.post(PREFIX + "/agents/heartbeat", json={**beat(), "agent_platform": "linux-x86_64-py312"}).raise_for_status()
    assert agent.get(PREFIX + "/agents/releases/latest").json()["version"] is None
    published = api.post(PREFIX + "/releases/publish-local")
    assert published.status_code == 200, published.text
    assert published.json()["version"] == "1.2.0"
    assert agent.get(PREFIX + "/agents/releases/latest").json()["version"] == "1.2.0"
    row = api.get(PREFIX + "/releases").json()[0]
    with zipfile.ZipFile(app.state.settings.data_dir / "releases" / row["sha256"]) as archive:
        assert 'VERSION = "1.2.0"' in archive.read("client/version.py").decode()
        assert 'VERSION = "1.2.0"' in archive.read("shared/protocol.py").decode()
    assert api.post(PREFIX + "/releases/publish-local").status_code == 409
    (source / "client/version.py").write_text('VERSION = "1.3.0"\n', encoding="utf-8")
    assert agent.get(PREFIX + "/agents/releases/latest").json()["version"] == "1.2.0"
    assert api.get(PREFIX + f"/devices/{device_id}").json()["update_needed"]


def test_remote_provision_and_end(app, api):
    body = registration()
    device_id = register(api, body).json()["id"]
    url = PREFIX + f"/devices/{device_id}/remote-sessions"
    assert api.post(url).status_code == 403
    auth = {"Authorization": "Bearer " + body["credential"]}
    token = api.post(PREFIX + "/agents/remote-credential", headers=auth).json()["credential"]
    remote = {"Authorization": "Bearer " + token}
    session = api.post(url, json={"mode": "control"}).json()
    assert session["url"].startswith("/remote/")
    assert api.get(PREFIX + "/remote/requests", headers=remote).json()[0]["mode"] == "control"
    assert api.post(PREFIX + "/remote-sessions/" + session["id"] + "/end").status_code == 200
    assert api.get(PREFIX + "/remote/requests", headers=remote).json() == []
    assert api.patch(PREFIX + f"/devices/{device_id}", json={"remote_enabled": False}).status_code == 422
    api.patch(PREFIX + f"/devices/{device_id}", json={"revoked": True}).raise_for_status()
    assert api.get(PREFIX + "/remote/requests", headers=remote).status_code == 401
