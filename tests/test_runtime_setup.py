import hashlib
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import client.runtime_setup as setup
import server.client_runtime as serving
import shared.client_runtime as pins
from test_core import PREFIX, beat, register, registration


def digest(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    root = tmp_path / "client-runtime-bundle"
    repo = root / pins.REPO
    (repo / "pool").mkdir(parents=True)
    (repo / "Packages").write_bytes(b"package index")
    (repo / "pool/example_1_amd64.deb").write_bytes(b"deb data")
    sums = (digest(b"package index") + "  Packages\n" +
            digest(b"deb data") + "  pool/example_1_amd64.deb\n").encode()
    (repo / "SHA256SUMS").write_bytes(sums)
    wheel = root / pins.WHEEL
    wheel.parent.mkdir(parents=True)
    wheel.write_bytes(b"wheel data")
    for module in (pins, setup):
        monkeypatch.setattr(module, "REPO_SUM", digest(sums))
        monkeypatch.setattr(module, "WHEEL_SUM", digest(b"wheel data"))
    return root


def test_server_bundle_and_verified_unpack(bundle, tmp_path):
    settings = SimpleNamespace(client_source_dir=tmp_path, data_dir=tmp_path / "data")
    archive = serving.runtime_archive(settings)
    assert serving.runtime_archive(settings) == archive
    repo, wheel = setup.unpack_runtime(archive, tmp_path / "unpacked")
    assert (repo / "pool/example_1_amd64.deb").read_bytes() == b"deb data"
    assert wheel.read_bytes() == b"wheel data"
    assert len(pins.repository_files(bundle)) == 4


@pytest.mark.parametrize("attack", ["changed_deb", "changed_manifest", "extra", "traversal", "compressed"])
def test_reject_tampered_runtime(bundle, tmp_path, attack):
    files = pins.repository_files(bundle)
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for name in files:
            data = (bundle / name).read_bytes()
            if attack == "changed_deb" and name.endswith(".deb"):
                data = b"modified"
            if attack == "changed_manifest" and name.endswith("SHA256SUMS"):
                data += b"extra"
            z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED if attack == "compressed" else zipfile.ZIP_STORED)
        if attack in ("extra", "traversal"):
            z.writestr("../escape" if attack == "traversal" else "extra", b"x")
    with pytest.raises(ValueError):
        setup.unpack_runtime(archive, tmp_path / "unpacked")
    assert not (tmp_path / "escape").exists()


def test_apt_uses_only_local_repository(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(setup.subprocess, "run", lambda args, **kwargs: calls.append((args, kwargs)))
    repo = tmp_path / "verified/apt/ubuntu-26.04-amd64"
    repo.mkdir(parents=True)
    setup.install_apt(repo, tmp_path)
    assert len(calls) == 2
    for args, kwargs in calls:
        assert args[0] == "apt-get" and kwargs["check"]
        assert "Dir::Etc::sourceparts=-" in args
        assert any(arg.startswith("Dir::Etc::sourcelist=") for arg in args)
        assert kwargs["env"]["DEBIAN_FRONTEND"] == "noninteractive"
    assert (tmp_path / "sources.list").read_text() == f"deb [trusted=yes] file:{repo} ./\n"
    assert "--no-remove" in calls[1][0]


def test_start_helper_for_active_wayland_session(monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        if args[:2] == ["loginctl", "list-sessions"]:
            return SimpleNamespace(stdout="1 1000 son seat0\n2 1001 other seat1\n")
        if args[:2] == ["loginctl", "show-session"]:
            value = "yes" if args[2] == "1" and "Active" in args else "no"
            if args[2] == "1" and "Type" in args:
                value = "wayland"
            return SimpleNamespace(stdout=value)
        return SimpleNamespace(returncode=1 if args[0] == "systemctl" else 0)

    monkeypatch.setattr(setup.subprocess, "run", run)
    monkeypatch.setattr(Path, "exists", lambda path: path.as_posix() == "/run/user/1000/bus")
    setup.start_wayland_helpers()
    launches = [args for args in calls if args[0] == "systemd-run"]
    assert len(launches) == 1
    assert "--uid=1000" in launches[0]
    assert "--property=BindsTo=session-1.scope" in launches[0]
    assert "--setenv=DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus" in launches[0]


def test_repository_rejects_modified_source(bundle):
    (bundle / pins.REPO / "pool/example_1_amd64.deb").write_bytes(b"modified")
    with pytest.raises(ValueError, match="SHA256"):
        pins.repository_files(bundle)


def test_runtime_endpoint_requires_agent(api):
    assert api.get(pins.ENDPOINT).status_code == 401


def test_runtime_download_for_enrolled_linux_agent(app, api, bundle, tmp_path):
    app.state.settings.client_source_dir = tmp_path
    body = registration()
    register(api, body).raise_for_status()
    auth = {"Authorization": "Bearer " + body["credential"]}
    assert api.get(pins.ENDPOINT, headers=auth).status_code == 409
    api.post(PREFIX + "/agents/heartbeat", headers=auth,
             json={**beat(), "agent_platform": pins.PLATFORM}).raise_for_status()
    reply = api.get(pins.ENDPOINT, headers=auth)
    assert reply.status_code == 200
    archive = tmp_path / "download.zip"
    archive.write_bytes(reply.content)
    setup.unpack_runtime(archive, tmp_path / "downloaded")


def test_update_stays_staged_until_runtime_ready(tmp_path, monkeypatch):
    from client.main import run_once
    from client.version import VERSION
    monkeypatch.setenv("FM_INSTALL_DIR", str(tmp_path))
    monkeypatch.delenv("FM_HEALTH_FILE", raising=False)
    monkeypatch.setattr("client.main.system_info", lambda: {})
    monkeypatch.setattr("client.time_sync.handle_time_sync", lambda client: None)
    result = tmp_path / "result.json"
    result.write_text(json.dumps({"job": "job-1", "status": "completed"}))
    posts = []

    class Reply:
        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            pass

        def json(self):
            return self.data

    class Client:
        def post(self, path, **kwargs):
            posts.append((path, kwargs.get("json")))
            return Reply({"interval": 10})

        def get(self, path):
            if path.endswith("/latest"):
                return Reply({"version": VERSION})
            return Reply({"transfers": [], "updates": [{"manifest": {"version": VERSION}}]})

    run_once(Client(), None, "Thiếu phụ thuộc")
    assert result.exists() and posts[-1][1]["status"] == "staged"
    run_once(Client(), None)
    assert not result.exists() and posts[-1][1]["status"] == "completed"


def test_newer_release_replaces_staged_job(app, api):
    from server.database import Release, UpdateJob
    body = registration()
    register(api, body).raise_for_status()
    auth = {"Authorization": "Bearer " + body["credential"]}
    api.post(PREFIX + "/agents/heartbeat", headers=auth,
             json={**beat(), "agent_platform": pins.PLATFORM}).raise_for_status()
    with app.state.sessions() as db:
        db.add(Release(version="1.2.0", platform=pins.PLATFORM, manifest={}, signature=""))
        db.commit()
    first = api.post(PREFIX + "/agents/updates/claim", headers=auth, json={"version": "1.1.1"}).json()["job_id"]
    api.post(PREFIX + f"/agents/updates/{first}/result", headers=auth,
             json={"status": "staged", "error": "Waiting for dependencies"}).raise_for_status()
    with app.state.sessions() as db:
        db.add(Release(version="1.3.0", platform=pins.PLATFORM, manifest={}, signature=""))
        db.commit()
    second = api.post(PREFIX + "/agents/updates/claim", headers=auth, json={"version": "1.2.0"}).json()["job_id"]
    with app.state.sessions() as db:
        assert db.get(UpdateJob, first).status == "failed"
        assert db.get(UpdateJob, second).status == "pending"
