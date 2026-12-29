"""GNOME Wayland capture and input through the current user's Mutter session."""
import asyncio
import collections
import concurrent.futures
import io
import subprocess
import threading

from shared.remote import validate_event

RD = "org.gnome.Mutter.RemoteDesktop"
SC = "org.gnome.Mutter.ScreenCast"
RD_PATH = "/org/gnome/Mutter/RemoteDesktop"
SC_PATH = "/org/gnome/Mutter/ScreenCast"
RD_SESSION = RD + ".Session"
SC_SESSION = SC + ".Session"
SC_STREAM = SC + ".Stream"
PROPERTIES = "org.freedesktop.DBus.Properties"

# Browser key names correspond to physical Linux evdev keys.
KEYCODES = dict(zip("1234567890", range(2, 12)))
KEYCODES.update(zip("qwertyuiop", range(16, 26)))
KEYCODES.update(zip("asdfghjkl", range(30, 39)))
KEYCODES.update(zip("zxcvbnm", range(44, 51)))
KEYCODES.update({
    "-": 12, "=": 13, "backspace": 14, "tab": 15, "[": 26, "]": 27,
    "enter": 28, "ctrl": 29, ";": 39, "'": 40, "shift": 42, "\\": 43,
    ",": 51, ".": 52, "/": 53, "alt": 56, "space": 57, "capslock": 58,
    "numlock": 69, "home": 102, "up": 103, "pageup": 104, "left": 105,
    "right": 106, "end": 107, "down": 108, "pagedown": 109, "insert": 110,
    "delete": 111, "win": 125, "esc": 1,
})
KEYCODES.update({f"f{i}": 58 + i for i in range(1, 11)})
KEYCODES.update({"f11": 87, "f12": 88})
BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}


class WaylandError(RuntimeError):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


def frame_size(width, height):
    if width <= 0 or height <= 0:
        raise ValueError("Invalid monitor size")
    scale = min(1, 1600 / width, 1000 / height)
    # RGB rows from GStreamer are aligned to four bytes.
    return max(4, int(width * scale) // 4 * 4), max(1, int(height * scale))


class Mutter:
    """Keep one D-Bus connection for the lifetime of all Mutter objects."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.bus = self.session = self.stream = None
        self.closed = threading.Event()
        self.node = None

    def run(self, coroutine, timeout=20):
        future = asyncio.run_coroutine_threadsafe(coroutine, self.loop)
        try:
            return future.result(timeout)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise RuntimeError("Mutter D-Bus timeout") from None

    async def call(self, destination, path, interface, member, signature="", body=None):
        from dbus_next import Message, MessageType
        reply = await self.bus.call(Message(destination=destination, path=path, interface=interface,
                                            member=member, signature=signature, body=body or []))
        if reply.message_type == MessageType.ERROR:
            raise RuntimeError(f"{member}: {reply.error_name}: {reply.body}")
        return reply.body

    async def get(self, destination, path, interface, prop):
        return (await self.call(destination, path, PROPERTIES, "Get", "ss", [interface, prop]))[0].value

    async def input_size(self, parameters):
        width, height = parameters["size"].value
        connector = parameters.get("output-name")
        display = "org.gnome.Mutter.DisplayConfig"
        state = await self.call(display, "/org/gnome/Mutter/DisplayConfig", display, "GetCurrentState")
        layout = state[3].get("layout-mode")
        if layout and layout.value == 2:
            return width, height
        for monitor in state[2]:
            if (connector and any(spec[0] == connector.value for spec in monitor[5])) or (not connector and monitor[4]):
                scale = monitor[2]
                return round(width * scale), round(height * scale)
        raise RuntimeError("Cannot determine monitor scale")

    async def start(self):
        from dbus_next import BusType, MessageType, Variant
        from dbus_next.aio import MessageBus
        self.bus = await MessageBus(bus_type=BusType.SESSION).connect()
        self.node = self.loop.create_future()

        def signal(message):
            if message.message_type != MessageType.SIGNAL:
                return
            if message.path == self.stream and message.interface == SC_STREAM:
                if message.member == "PipeWireStreamAdded" and not self.node.done():
                    self.node.set_result(message.body[0])
                elif message.member == "PipeWireStreamAddedV2" and not self.node.done():
                    self.node.set_result(message.body[0]["node-id"].value)
            if message.path == self.session and message.interface == RD_SESSION and message.member == "Closed":
                self.closed.set()
                if not self.node.done():
                    self.node.set_exception(RuntimeError("Mutter closed the session"))

        self.bus.add_message_handler(signal)
        for interface in (SC_STREAM, RD_SESSION):
            await self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                            "AddMatch", "s", [f"type='signal',interface='{interface}'"])
        self.session = (await self.call(RD, RD_PATH, RD, "CreateSession"))[0]
        session_id = await self.get(RD, self.session, RD_SESSION, "SessionId")
        cast = (await self.call(SC, SC_PATH, SC, "CreateSession", "a{sv}",
                                [{"remote-desktop-session-id": Variant("s", session_id)}]))[0]
        self.stream = (await self.call(SC, cast, SC_SESSION, "RecordMonitor", "sa{sv}",
                                       ["", {"cursor-mode": Variant("u", 1)}]))[0]
        await self.call(RD, self.session, RD_SESSION, "Start")
        node = await asyncio.wait_for(self.node, 15)
        parameters = await self.get(SC, self.stream, SC_STREAM, "Parameters")
        return node, tuple(parameters["size"].value), await self.input_size(parameters)

    def open(self):
        return self.run(self.start(), 35)

    def notify(self, method, signature, body):
        self.run(self.call(RD, self.session, RD_SESSION, method, signature, body), 5)

    async def shutdown(self):
        if self.bus:
            if self.session:
                try:
                    await self.call(RD, self.session, RD_SESSION, "Stop")
                except Exception:
                    pass
            self.bus.disconnect()

    def close(self):
        try:
            self.run(self.shutdown(), 5)
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join(timeout=5)
            if not self.thread.is_alive():
                self.loop.close()


class WaylandInput:
    def __init__(self, mutter, size):
        self.mutter = mutter
        self.width, self.height = size
        self.keys, self.buttons = set(), set()

    def release(self):
        for key in list(self.keys):
            try:
                self.mutter.notify("NotifyKeyboardKeycode", "ub", [KEYCODES[key], False])
            except Exception:
                pass
        for button in list(self.buttons):
            try:
                self.mutter.notify("NotifyPointerButton", "ib", [BUTTONS[button], False])
            except Exception:
                pass
        self.keys.clear()
        self.buttons.clear()

    def apply(self, raw):
        event = validate_event(raw)
        if not event:
            return
        kind = event["type"]
        if kind == "release":
            self.release()
        elif kind in ("move", "down", "up", "scroll"):
            x = min(self.width - 1, event["x"] * self.width)
            y = min(self.height - 1, event["y"] * self.height)
            self.mutter.notify("NotifyPointerMotionAbsolute", "sdd", [self.mutter.stream, float(x), float(y)])
            if kind == "down" and event["button"] not in self.buttons:
                self.mutter.notify("NotifyPointerButton", "ib", [BUTTONS[event["button"]], True])
                self.buttons.add(event["button"])
            elif kind == "up" and event["button"] in self.buttons:
                self.mutter.notify("NotifyPointerButton", "ib", [BUTTONS[event["button"]], False])
                self.buttons.remove(event["button"])
            elif kind == "scroll" and event["delta"]:
                self.mutter.notify("NotifyPointerAxisDiscrete", "ui", [0, -event["delta"]])
        elif kind == "keydown" and event["key"] not in self.keys:
            self.mutter.notify("NotifyKeyboardKeycode", "ub", [KEYCODES[event["key"]], True])
            self.keys.add(event["key"])
        elif kind == "keyup" and event["key"] in self.keys:
            self.mutter.notify("NotifyKeyboardKeycode", "ub", [KEYCODES[event["key"]], False])
            self.keys.remove(event["key"])


class WaylandCapture:
    def __init__(self):
        self.mutter = self.controller = self.process = None
        self.condition = threading.Condition()
        self.latest = None
        self.errors = collections.deque(maxlen=8)
        self.reader = self.stderr_reader = None

    def __enter__(self):
        try:
            self.mutter = Mutter()
            try:
                node, size, input_size = self.mutter.open()
                self.controller = WaylandInput(self.mutter, input_size)
            except Exception as exc:
                raise WaylandError("wayland_unavailable", str(exc)) from exc
            self.size = frame_size(*size)
            width, height = self.size
            pipeline = ["gst-launch-1.0", "-q", "pipewiresrc", f"path={node}", "!",
                        "video/x-raw,max-framerate=4/1", "!", "videoconvert", "!", "videoscale", "add-borders=false", "!",
                        f"video/x-raw,format=RGB,width={width},height={height},pixel-aspect-ratio=1/1",
                        "!", "fdsink", "fd=1", "sync=false"]
            try:
                self.process = subprocess.Popen(pipeline, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.reader = threading.Thread(target=self.read_frames, daemon=True)
                self.stderr_reader = threading.Thread(target=self.read_errors, daemon=True)
                self.reader.start()
                self.stderr_reader.start()
                with self.condition:
                    if not self.condition.wait_for(lambda: self.latest is not None or self.process.poll() is not None, 20):
                        raise RuntimeError("Timed out waiting for a PipeWire frame")
                if self.latest is None:
                    raise RuntimeError("GStreamer ended before producing a frame")
            except Exception as exc:
                raise WaylandError("capture_failed", str(exc)) from exc
            return self
        except BaseException:
            self.close()
            raise

    def read_frames(self):
        count = self.size[0] * self.size[1] * 3
        try:
            while True:
                frame = self.process.stdout.read(count)
                if len(frame) != count:
                    break
                with self.condition:
                    self.latest = frame
                    self.condition.notify_all()
        finally:
            with self.condition:
                self.condition.notify_all()

    def read_errors(self):
        for line in self.process.stderr:
            self.errors.append(line.decode("utf-8", "replace").strip()[:300])

    def jpeg(self):
        from PIL import Image
        if self.mutter.closed.is_set() or self.process.poll() is not None or not self.reader.is_alive():
            raise WaylandError("capture_failed", "PipeWire capture stopped: " + " ".join(self.errors))
        with self.condition:
            frame = self.latest
        image = Image.frombytes("RGB", self.size, frame)
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=65)
        return out.getvalue()

    def apply(self, event):
        try:
            self.controller.apply(event)
        except Exception as exc:
            raise WaylandError("input_failed", str(exc)) from exc

    def close(self):
        if self.controller:
            self.controller.release()
        if self.process:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            for thread in (self.reader, self.stderr_reader):
                if thread:
                    thread.join(timeout=2)
            self.process.stdout.close()
            self.process.stderr.close()
        if self.mutter:
            self.mutter.close()

    def __exit__(self, *_):
        self.close()
