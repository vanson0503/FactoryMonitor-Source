from pathlib import Path

import pytest

from client import hardware_guard


def make_sysfs(tmp_path, dmi, mac):
    uuid_file = tmp_path / "class/dmi/id/product_uuid"
    uuid_file.parent.mkdir(parents=True)
    uuid_file.write_text(dmi)
    nic = tmp_path / "class/net/ens33"
    (nic / "device").mkdir(parents=True)
    (nic / "address").write_text(mac)
    (nic / "addr_assign_type").write_text("0")
    return hardware_guard.hardware_snapshot(tmp_path)


def test_clone_with_new_hardware_is_rejected(tmp_path):
    first = make_sysfs(tmp_path / "first", "4200a692-1111-2222-3333-444444444444", "00:50:56:aa:bb:01")
    second = make_sysfs(tmp_path / "second", "4200a692-1111-2222-3333-555555555555", "00:50:56:aa:bb:02")
    assert hardware_guard.hardware_matches(first, first)
    assert not hardware_guard.hardware_matches(first, second)
    assert len(first["system_uuid"]) == 64


def test_same_dmi_different_permanent_mac_is_rejected(tmp_path):
    uuid = "4200a692-1111-2222-3333-444444444444"
    first = make_sysfs(tmp_path / "first", uuid, "00:50:56:aa:bb:01")
    second = make_sysfs(tmp_path / "second", uuid, "00:50:56:aa:bb:02")
    assert not hardware_guard.hardware_matches(first, second)


def test_hardware_guard_stops_before_agent_on_mismatch(tmp_path, monkeypatch):
    config = tmp_path / "config/device.json"
    config.parent.mkdir(parents=True)
    config.write_text('{"hardware_identity":{"system_uuid":"old","macs":[]}}')
    monkeypatch.setenv("FM_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(hardware_guard.os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(hardware_guard, "hardware_snapshot", lambda: {"system_uuid": "new", "macs": []})
    calls = []
    monkeypatch.setattr(hardware_guard, "schedule_uninstall", lambda: calls.append("uninstall"))
    with pytest.raises(RuntimeError, match="Đã lên lịch gỡ"):
        hardware_guard.main()
    assert calls == ["uninstall"]


def test_mismatch_schedules_separate_cleanup_service(tmp_path, monkeypatch):
    script = tmp_path / "cleanup.sh"
    script.write_text("#!/bin/bash\necho cleanup\n")
    monkeypatch.setattr(hardware_guard, "UNINSTALL_SCRIPT", script)
    monkeypatch.setattr(hardware_guard, "RUN_DIR", tmp_path)
    commands = []
    monkeypatch.setattr(hardware_guard.subprocess, "run", lambda args, **kw: commands.append(args))
    hardware_guard.schedule_uninstall()
    assert commands[0][0] == "systemd-run"
    assert commands[0][-2] == "/bin/bash"
    assert Path(commands[0][-1]).read_bytes() == script.read_bytes()
