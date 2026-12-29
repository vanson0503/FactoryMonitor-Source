from client.remote_desktop import InputController, websocket_url
from shared.remote import validate_event
from test_core import PREFIX, register, registration


def test_remote_relay_control_and_end(api):
    body = registration()
    did = register(api, body).json()["id"]
    token = api.post(PREFIX + "/agents/remote-credential",
                     headers={"Authorization": "Bearer " + body["credential"]}).json()["credential"]
    sid = api.post(PREFIX + f"/devices/{did}/remote-sessions", json={"mode": "control"}).json()["id"]
    with api.websocket_connect(f"/ws/remote/{sid}/browser", headers={"origin": "http://testserver"}) as browser:
        assert browser.receive_json()["status"] == "requested"
        with api.websocket_connect(f"/ws/remote/{sid}/device",
                                   headers={"Authorization": "Bearer " + token}) as device:
            assert device.receive_json()["status"] == "active"
            assert browser.receive_json()["status"] == "active"
            frame = b"\xff\xd8test-frame"
            device.send_bytes(frame)
            assert browser.receive_bytes() == frame
            browser.send_json({"type": "keydown", "key": "a"})
            assert device.receive_json() == {"type": "input", "event": {"type": "keydown", "key": "a"}}
    assert api.get(PREFIX + "/remote-sessions").json()[0]["status"] == "ended"


def test_remote_event_validation_and_url():
    assert validate_event({"type": "keydown", "key": "invalid"}) is None
    assert validate_event({"type": "move", "x": 2, "y": 0}) is None
    assert validate_event({"type": "down", "x": 0, "y": 1, "button": "left"})["button"] == "left"
    assert websocket_url("https://server.lan", "abc") == "wss://server.lan/ws/remote/abc/device"


def test_input_release():
    class Gui:
        def __init__(self):
            self.calls = []
        def __getattr__(self, name):
            return lambda *args, **kwargs: self.calls.append((name, args, kwargs))
    gui = Gui()
    controller = InputController(gui, {"left": 0, "top": 0, "width": 100, "height": 50})
    controller.apply({"type": "keydown", "key": "ctrl"})
    controller.apply({"type": "down", "x": 0.5, "y": 0.5, "button": "left"})
    controller.release()
    assert not controller.keys and not controller.buttons
    assert {"keyUp", "mouseUp"}.issubset({c[0] for c in gui.calls})
