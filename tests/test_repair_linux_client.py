import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import repair_linux_client as repair
from server.local_release import build_local_release


PROJECT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("healthy", [True, False])
def test_recovery_preserves_previous_release(tmp_path, monkeypatch, healthy):
    root = tmp_path / "install"
    (root / "releases/old").mkdir(parents=True)
    (root / "active.json").write_text('{"release": "releases/old"}')
    (root / "supervisor.py").write_text("old supervisor")
    (root / "pending.json").write_text("old pending")
    calls = []
    monkeypatch.setattr(repair, "systemctl", lambda *args: calls.append(args))
    monkeypatch.setattr(repair.subprocess, "run", lambda *a, **kw: None)
    def check():
        if not healthy:
            raise RuntimeError("service failed")
    monkeypatch.setattr(repair, "wait_healthy", check)
    if healthy:
        repair.recover(PROJECT, root)
        active = json.loads((root / "active.json").read_text())["release"]
        assert (root / active / "client/main.py").stat().st_size > 0
        assert not (root / "pending.json").exists()
        assert list(root.glob("recovery-backup-*/pending.json"))
    else:
        with pytest.raises(RuntimeError, match="service failed"):
            repair.recover(PROJECT, root)
        assert json.loads((root / "active.json").read_text())["release"] == "releases/old"
        assert (root / "supervisor.py").read_text() == "old supervisor"
        assert (root / "pending.json").read_text() == "old pending"
    assert calls[:2] == [("stop", repair.SERVICE), ("start", repair.SERVICE)]


def test_publish_rejects_empty_main(tmp_path):
    (tmp_path / "client").mkdir()
    (tmp_path / "shared").mkdir()
    (tmp_path / "client/main.py").touch()
    (tmp_path / "client/version.py").write_text('VERSION = "1.0.0"')
    (tmp_path / "shared/protocol.py").write_text("VERSION = '1.0.0'")
    with pytest.raises(ValueError, match="client/main.py"):
        build_local_release(SimpleNamespace(client_source_dir=tmp_path), "linux-x86_64-py312", "1.0.0")
