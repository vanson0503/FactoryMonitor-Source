import pytest
import psutil
import subprocess
import sys
from test_core import register, registration
from client import automation as worker


@pytest.mark.parametrize("action", ["restart", "update"])
def test_automation_dispatch(api, action):
    body = registration()
    device = register(api,body).json()["id"]
    auth = {"Authorization":"Bearer "+body["credential"]}
    token = api.post("/api/v1/agents/remote-credential",headers=auth).json()["credential"]
    auth = {"Authorization":"Bearer "+token}
    task = api.post("/api/v1/automation",json={"name":"My app","action":action}).json()["id"]
    route = f"/api/v1/automation/{task}/run"
    assert api.post(route,json={"devices":[device]}).status_code == 200
    assert api.post(route,json={"devices":[device]}).status_code == 409
    claim = "/api/v1/agents/automation/claim"
    job = api.post(claim,headers=auth).json()
    assert job["action"] == action
    assert api.post(claim,headers=auth).json() is None
    for state in ("opening","waiting","success"):
        api.post(f"/api/v1/agents/automation/{job['id']}/progress",headers=auth,json={"state":state}).raise_for_status()
    assert api.get("/api/v1/automation").json()["runs"][0]["state"] == "success"


@pytest.mark.parametrize("action", ["restart","update"])
@pytest.mark.parametrize("visible", [True,False])
def test_wait_for_window(action, visible, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pathlib import Path
    main = tmp_path/"myapp"
    main.write_bytes(b"\x7fELF")
    monkeypatch.setattr(worker.os,"geteuid",lambda:1000,raising=False)
    monkeypatch.setattr(Path,"read_text",lambda *a, **kw:"MAIN_APP=main\nUPDATE_APP=updater\nMAIN_WINDOW_TITLE=Editor")
    monkeypatch.setattr(worker,"target",lambda value:([value],main))
    monkeypatch.setattr(worker,"matching",lambda exe:[])
    monkeypatch.setattr(worker.psutil,"wait_procs",lambda *a,**kw:([],[]))
    launched = []
    monkeypatch.setattr(worker.subprocess,"Popen",lambda argv,**kw:launched.append(argv))
    clock = iter([0,1,130])
    monkeypatch.setattr(worker.time,"monotonic",lambda:next(clock))
    monkeypatch.setattr(worker.time,"sleep",lambda sec:None)
    window = SimpleNamespace(visible=lambda pids,title:visible and title=="Editor")
    if visible:
        worker.execute(action,lambda *a:None,window)
    else:
        with pytest.raises(RuntimeError,match="Hết thời gian"):
            worker.execute(action,lambda *a:None,window)
    assert launched == [["main" if action=="restart" else "updater"]]

def test_custom_case_dispatch(api):
    body = registration()
    device = register(api,body).json()["id"]
    token = api.post("/api/v1/agents/remote-credential",headers={"Authorization":"Bearer "+body["credential"]}).json()["credential"]
    steps = [{"op":"open","app":"APP_INSPECTOR","title":""},
             {"op":"wait","app":"APP_INSPECTOR","title":"Inspection"},
             {"op":"open","app":"MAIN_APP","title":""},
             {"op":"wait","app":"MAIN_APP","title":"Editor"}]
    assert api.post("/api/v1/automation",json={"name":"Invalid","steps":steps[:-1]}).status_code == 422
    task = api.post("/api/v1/automation",json={"name":"Inspection","steps":steps}).json()["id"]
    api.post(f"/api/v1/automation/{task}/run",json={"devices":[device]}).raise_for_status()
    job = api.post("/api/v1/agents/automation/claim",headers={"Authorization":"Bearer "+token}).json()
    assert job["action"] == steps


def test_close_only_finishes_after_process_exits_without_window_wait(api, tmp_path, monkeypatch):
    from types import SimpleNamespace

    body = registration()
    device = register(api, body).json()["id"]
    agent_auth = {"Authorization": "Bearer " + body["credential"]}
    token = api.post("/api/v1/agents/remote-credential", headers=agent_auth).json()["credential"]
    remote_auth = {"Authorization": "Bearer " + token}
    steps = [{"op": "close", "app": "/usr/share/applications/org.gnome.Calculator.desktop"}]
    task = api.post("/api/v1/automation", json={"name": "Close Calculator", "steps": steps}).json()["id"]
    api.post(f"/api/v1/automation/{task}/run", json={"devices": [device]}).raise_for_status()
    assert api.get("/api/v1/automation").json()["runs"][0]["state"] == "queued"
    job = api.post("/api/v1/agents/automation/claim", headers=remote_auth).json()
    assert job["action"] == [{**steps[0], "title": ""}]
    assert api.get("/api/v1/automation").json()["runs"][0]["state"] == "running"

    executable = tmp_path / "calculator"
    executable.write_bytes(b"\x7fELF")
    monkeypatch.setattr(worker.os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(worker, "target", lambda path: ([path], executable))
    monkeypatch.setattr(worker, "Windows", lambda: pytest.fail("Close-only case opened window inspection"))
    monkeypatch.setattr(worker, "matching", lambda exe: [])
    client = SimpleNamespace(post=lambda path, json: api.post(path, json=json, headers=remote_auth))
    worker.run_job(client, job)
    assert api.get("/api/v1/automation").json()["runs"][0]["state"] == "success"


def test_absolute_paths_do_not_require_apps_config(monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    monkeypatch.setattr(worker.os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(Path, "read_text", lambda *a, **kw: pytest.fail("Unexpected apps.conf read"))
    monkeypatch.setattr(worker, "target", lambda path: ([path], path))
    monkeypatch.setattr(worker, "validate_program", lambda path: None)
    calls = []
    monkeypatch.setattr(worker, "close_program", lambda path: calls.append(("close", str(path))))
    monkeypatch.setattr(worker.subprocess, "Popen", lambda args, **kw: calls.append(("open", args[0])))
    monkeypatch.setattr(worker, "wait_window", lambda path, title, windows: calls.append(("wait", str(path), title)))
    steps = [
        {"op": "close", "app": "/usr/share/applications/org.gnome.Calculator.desktop"},
        {"op": "open", "app": "/usr/share/applications/org.gnome.Calendar.desktop"},
        {"op": "wait", "app": "/usr/share/applications/org.gnome.Calendar.desktop", "title": "Calendar"},
    ]
    worker.execute(steps, lambda *args: None, SimpleNamespace())
    assert calls == [("close", steps[0]["app"]), ("open", steps[1]["app"]),
                     ("wait", steps[2]["app"], "Calendar")]


def test_legacy_case_without_config_explains_fix(monkeypatch):
    from pathlib import Path

    monkeypatch.setattr(worker.os, "geteuid", lambda: 1000, raising=False)
    def missing(*args, **kwargs):
        raise FileNotFoundError("apps.conf")
    monkeypatch.setattr(Path, "read_text", missing)
    with pytest.raises(ValueError, match="đường dẫn tuyệt đối"):
        worker.execute("restart", lambda *args: None, None)


def test_missing_later_app_does_not_close_first_app(monkeypatch):
    monkeypatch.setattr(worker.os, "geteuid", lambda: 1000, raising=False)
    def resolve(path):
        if path == "/missing.desktop":
            raise FileNotFoundError(path)
        return ["gio", "launch", path], path
    monkeypatch.setattr(worker, "target", resolve)
    monkeypatch.setattr(worker, "validate_program", lambda path: None)
    monkeypatch.setattr(worker, "Windows", lambda: pytest.fail("Opened AT-SPI before validating paths"))
    monkeypatch.setattr(worker, "close_program", lambda path: pytest.fail("Closed app before validating paths"))
    action = [{"op": "close", "app": "/calculator.desktop"},
              {"op": "open", "app": "/missing.desktop"},
              {"op": "wait", "app": "/missing.desktop", "title": "Calendar"}]
    with pytest.raises(ValueError, match="Bước 2: Không tìm thấy file /missing.desktop"):
        worker.execute(action, lambda *args: None, None)


def test_close_program_terminates_running_process(monkeypatch):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    process = psutil.Process(child.pid)
    try:
        monkeypatch.setattr(worker, "matching", lambda exe: [process] if child.poll() is None else [])
        worker.close_program("test executable")
        assert child.wait(timeout=5) is not None
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)


def test_open_wait_reports_success_only_when_window_appears(monkeypatch):
    monkeypatch.setattr(worker.os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(worker, "target", lambda path: ([path], path))
    monkeypatch.setattr(worker, "validate_program", lambda path: None)
    actions = []
    monkeypatch.setattr(worker, "close_program", lambda path: actions.append("close"))
    monkeypatch.setattr(worker.subprocess, "Popen", lambda args, **kw: actions.append("open"))
    def wait_for_window(path, title, windows):
        actions.append("wait")
        if not windows.visible():
            raise RuntimeError("Chưa có cửa sổ")
    monkeypatch.setattr(worker, "wait_window", wait_for_window)
    steps = [{"op": "close", "app": "/calculator"},
             {"op": "open", "app": "/monitor"},
             {"op": "wait", "app": "/monitor", "title": "System Monitor"}]
    states = []
    with pytest.raises(RuntimeError, match="Chưa có cửa sổ"):
        worker.execute(steps, lambda state, detail: states.append(state), type("Window", (), {"visible": lambda self: False})())
    assert actions == ["close", "open", "wait"]
    assert states == ["closing", "opening", "waiting"]
    actions.clear()
    worker.execute(steps, lambda state, detail: None, type("Window", (), {"visible": lambda self: True})())
    assert actions == ["close", "open", "wait"]


def test_worker_reports_failure_and_success_to_dashboard(api, monkeypatch):
    from types import SimpleNamespace

    body = registration()
    device = register(api, body).json()["id"]
    agent_auth = {"Authorization": "Bearer " + body["credential"]}
    token = api.post("/api/v1/agents/remote-credential", headers=agent_auth).json()["credential"]
    remote_auth = {"Authorization": "Bearer " + token}
    client = SimpleNamespace(post=lambda path, json: api.post(path, json=json, headers=remote_auth))
    steps = [{"op": "wait", "app": "/usr/bin/example", "title": "Example"}]
    for should_fail in (True, False):
        task = api.post("/api/v1/automation", json={"name": "Check", "steps": steps}).json()["id"]
        api.post(f"/api/v1/automation/{task}/run", json={"devices": [device]}).raise_for_status()
        job = api.post("/api/v1/agents/automation/claim", headers=remote_auth).json()
        if should_fail:
            def fail(action, report, windows):
                raise ValueError("Bước 1: không có cửa sổ")
            monkeypatch.setattr(worker, "execute", fail)
        else:
            def succeed(action, report, windows):
                report("waiting", "Bước 1")
            monkeypatch.setattr(worker, "execute", succeed)
        worker.run_job(client, job)
        run = api.get("/api/v1/automation").json()["runs"][0]
        assert run["state"] == ("failed" if should_fail else "success")
        if should_fail:
            assert "không có cửa sổ" in run["detail"]
