import asyncio
import json
import sys
from types import ModuleType
from types import SimpleNamespace

import pytest

from client.remote_desktop import run_wayland_session, is_wayland
from client.wayland_remote import KEYCODES, WaylandInput, frame_size, Mutter, RD_SESSION, SC_STREAM
from shared.remote import KEYS, REMOTE_ERRORS
from test_core import PREFIX, register, registration


def test_key_mapping_and_frame_sizes():
    assert set(KEYCODES) == set(KEYS)
    assert frame_size(3840, 2160) == (1600, 900)
    assert frame_size(1365, 768) == (1364, 768)
    assert frame_size(800, 600) == (800, 600)


def test_wayland_input_and_release():
    class FakeMutter:
        stream = "/stream/1"

        def __init__(self):
            self.calls = []

        def notify(self, method, signature, body):
            self.calls.append((method, signature, body))

    mutter = FakeMutter()
    control = WaylandInput(mutter, (1920, 1080))
    control.apply({"type": "keydown", "key": "ctrl"})
    control.apply({"type": "down", "x": 0.5, "y": 1, "button": "right"})
    control.apply({"type": "scroll", "x": 0, "y": 0, "delta": 3})
    control.release()
    assert ("NotifyPointerMotionAbsolute", "sdd", ["/stream/1", 960.0, 1079.0]) in mutter.calls
    assert ("NotifyPointerAxisDiscrete", "ui", [0, -3]) in mutter.calls
    assert ("NotifyKeyboardKeycode", "ub", [29, False]) in mutter.calls
    assert ("NotifyPointerButton", "ib", [0x111, False]) in mutter.calls
    assert not control.keys and not control.buttons


def test_monitor_scale_for_absolute_input():
    async def check():
        mutter = Mutter.__new__(Mutter)
        async def call(*args):
            return [1, [], [[0, 0, 1.5, 0, True, [["Virtual-1", "", "", ""]], {}]],
                    {"layout-mode": SimpleNamespace(value=1)}]
        mutter.call = call
        params = {"size": SimpleNamespace(value=[1280, 720]),
                  "output-name": SimpleNamespace(value="Virtual-1")}
        assert await mutter.input_size(params) == (1920, 1080)
    asyncio.run(check())


def test_mutter_session_lifecycle(monkeypatch):
    class Bus:
        def __init__(self, **kwargs):
            self.handler = None
            self.disconnected = False

        async def connect(self):
            return self

        def add_message_handler(self, handler):
            self.handler = handler

        def disconnect(self):
            self.disconnected = True

    class Variant:
        def __init__(self, signature, value):
            self.value = value

    dbus = ModuleType("dbus_next")
    dbus.BusType = SimpleNamespace(SESSION=1)
    dbus.MessageType = SimpleNamespace(SIGNAL=4)
    dbus.Variant = Variant
    aio = ModuleType("dbus_next.aio")
    aio.MessageBus = Bus
    monkeypatch.setitem(sys.modules, "dbus_next", dbus)
    monkeypatch.setitem(sys.modules, "dbus_next.aio", aio)
    calls = []

    async def call(self, destination, path, interface, member, signature="", body=None):
        calls.append(member)
        if member == "CreateSession":
            return ["/remote"] if not signature else ["/cast"]
        if member == "RecordMonitor":
            return ["/stream"]
        if member == "Start":
            self.bus.handler(SimpleNamespace(message_type=4, path="/stream", interface=SC_STREAM,
                                             member="PipeWireStreamAdded", body=[42]))
        if member == "GetCurrentState":
            return [1, [], [[0, 0, 1, 0, True, [["DP-1", "", "", ""]], {}]], {}]
        return []

    async def get(self, destination, path, interface, prop):
        return "session-id" if interface == RD_SESSION else {
            "size": Variant("(ii)", [1920, 1080]), "output-name": Variant("s", "DP-1")}

    monkeypatch.setattr(Mutter, "call", call)
    monkeypatch.setattr(Mutter, "get", get)
    mutter = Mutter()
    try:
        assert mutter.open() == (42, (1920, 1080), (1920, 1080))
    finally:
        mutter.close()
    assert calls.index("RecordMonitor") < calls.index("Start") < calls.index("Stop")
    assert mutter.bus.disconnected


def test_wayland_detection(monkeypatch):
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert is_wayland()
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    assert not is_wayland()


def test_wayland_websocket_frames_and_input(monkeypatch):
    import websockets.sync.client
    import client.remote_desktop
    import client.wayland_remote
    sent, inputs = [], []

    class Socket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def send(self, data):
            sent.append(data)

        def recv(self, timeout):
            if not inputs:
                return json.dumps({"type": "input", "event": {"type": "keydown", "key": "a"}})
            raise RuntimeError("stop test")

    class Capture:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def jpeg(self):
            return b"\xff\xd8frame"

        def apply(self, event):
            inputs.append(event)

    monkeypatch.setattr(websockets.sync.client, "connect", lambda *args, **kwargs: Socket())
    monkeypatch.setattr(client.wayland_remote, "WaylandCapture", Capture)
    monkeypatch.setattr(client.remote_desktop, "time", SimpleNamespace(monotonic=lambda: 0.0))
    with pytest.raises(RuntimeError, match="stop test"):
        run_wayland_session({"server_url": "http://localhost", "credential": "test"},
                            {"id": "test", "mode": "control"})
    assert sent == [b"\xff\xd8frame"]
    assert inputs == [{"type": "keydown", "key": "a"}]


def test_remote_error_is_forwarded_to_browser(api):
    body = registration()
    did = register(api, body).json()["id"]
    token = api.post(PREFIX + "/agents/remote-credential",
                     headers={"Authorization": "Bearer " + body["credential"]}).json()["credential"]
    sid = api.post(PREFIX + f"/devices/{did}/remote-sessions", json={"mode": "control"}).json()["id"]
    with api.websocket_connect(f"/ws/remote/{sid}/browser", headers={"origin": "http://testserver"}) as browser:
        browser.receive_json()
        with api.websocket_connect(f"/ws/remote/{sid}/device",
                                   headers={"Authorization": "Bearer " + token}) as device:
            device.receive_json()
            browser.receive_json()
            device.send_json({"type": "error", "code": "capture_failed"})
            assert browser.receive_json() == {"type": "error", "message": REMOTE_ERRORS["capture_failed"]}
    assert api.get(PREFIX + "/remote-sessions").json()[0]["status"] == "ended"
