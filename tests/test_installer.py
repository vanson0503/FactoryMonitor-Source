from fastapi.testclient import TestClient
from client.config import config_path, load_config
from client.installer import install
from client.lock import agent_lock
import pytest


def test_installer_preserves_identity_and_handles_duplicate(app, tmp_path, monkeypatch):
    monkeypatch.setattr("client.installer.httpx.Client", lambda **kwargs: TestClient(app))
    monkeypatch.setattr("client.installer.hardware_snapshot", lambda: {"system_uuid": "test-hardware", "macs": []})
    monkeypatch.setenv("FM_DATA_DIR", str(tmp_path / "first"))
    install("LINE1", "http://localhost:8000", "enrollment-test", tmp_path / "files", allow_local=True)
    original = load_config()
    install("IGNORED", "http://localhost:8000", "enrollment-test", tmp_path / "files", allow_local=True)
    assert load_config().device_uuid == original.device_uuid
    assert load_config().credential == original.credential
    assert load_config().hardware_identity == {"system_uuid": "test-hardware", "macs": []}
    assert load_config().registered
    monkeypatch.setenv("FM_DATA_DIR", str(tmp_path / "second"))
    with pytest.raises(ValueError, match="Tên đã tồn tại"):
        install("line1", "http://localhost:8000", "enrollment-test", tmp_path / "files2", allow_local=True)
    pending = load_config()
    assert not pending.registered
    from client.config import atomic_json
    pending.device_name = "LINE2"
    atomic_json(config_path(), pending.model_dump())
    install("LINE2", "http://localhost:8000", "enrollment-test", tmp_path / "files2", allow_local=True)
    assert load_config().device_uuid == pending.device_uuid


def test_single_agent_lock(tmp_path, monkeypatch):
    monkeypatch.setenv("FM_DATA_DIR", str(tmp_path))
    with agent_lock():
        with pytest.raises(RuntimeError):
            with agent_lock():
                pass
    with agent_lock():
        pass
