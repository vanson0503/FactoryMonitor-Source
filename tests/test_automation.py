import pytest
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
    monkeypatch.setattr(Path,"read_text",lambda *a:"MAIN_APP=main\nUPDATE_APP=updater\nMAIN_WINDOW_TITLE=Editor")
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
