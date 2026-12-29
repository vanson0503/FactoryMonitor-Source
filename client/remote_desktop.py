"""Interactive desktop helper. Run in the logged-in user's desktop session."""
import argparse
import io
import json
import logging
import os
import signal
import ssl
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
import httpx
from shared.remote import validate_event
from .config import check_url

log = logging.getLogger("factorymonitor.remote")


def is_wayland():
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    return session == "wayland" or (not session and bool(os.environ.get("WAYLAND_DISPLAY")))


def websocket_url(base, sid):
    p = urlsplit(base)
    return urlunsplit(("wss" if p.scheme == "https" else "ws", p.netloc,
                       p.path.rstrip("/") + "/ws/remote/" + sid + "/device", "", ""))


class InputController:
    def __init__(self, gui, monitor):
        self.gui, self.monitor = gui, monitor
        self.keys, self.buttons = set(), set()

    def release(self):
        for key in list(self.keys):
            self.gui.keyUp(key)
        for button in list(self.buttons):
            self.gui.mouseUp(button=button)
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
            m = self.monitor
            x = m["left"] + min(m["width"] - 1, int(event["x"] * m["width"]))
            y = m["top"] + min(m["height"] - 1, int(event["y"] * m["height"]))
            self.gui.moveTo(x, y, _pause=False)
            if kind == "down" and event["button"] not in self.buttons:
                self.gui.mouseDown(button=event["button"], _pause=False)
                self.buttons.add(event["button"])
            elif kind == "up" and event["button"] in self.buttons:
                self.gui.mouseUp(button=event["button"], _pause=False)
                self.buttons.remove(event["button"])
            elif kind == "scroll":
                self.gui.scroll(event["delta"], _pause=False)
        elif kind == "keydown" and event["key"] not in self.keys:
            self.gui.keyDown(event["key"], _pause=False)
            self.keys.add(event["key"])
        elif kind == "keyup" and event["key"] in self.keys:
            self.gui.keyUp(event["key"], _pause=False)
            self.keys.remove(event["key"])


def run_session(config, request):
    if is_wayland():
        return run_wayland_session(config, request)
    import mss
    import pyautogui
    import tkinter as tk
    from PIL import Image
    from websockets.sync.client import connect
    headers = {"Authorization": "Bearer " + config["credential"]}
    context = ssl.create_default_context(cafile=config.get("ca_file") or None)
    with mss.mss() as capture:
        monitor = capture.monitors[1]
        controller = InputController(pyautogui, monitor)
        stopped = False
        root = tk.Tk()
        root.title("FactoryMonitor Remote")
        root.attributes("-topmost", True)
        root.geometry("+20+20")
        def stop():
            nonlocal stopped
            stopped = True
        root.protocol("WM_DELETE_WINDOW", stop)
        tk.Label(root, text="FactoryMonitor Remote đang hoạt động", padx=12, pady=8).pack()
        tk.Button(root, text="Dừng remote", command=stop).pack(pady=4)
        try:
            with connect(websocket_url(config["server_url"], request["id"]), additional_headers=headers,
                         ssl=context if config["server_url"].startswith("https:") else None,
                         max_size=2048, open_timeout=10) as ws:
                next_frame = 0.0
                while not stopped:
                    root.update()
                    tick = time.monotonic()
                    if tick >= next_frame:
                        shot = capture.grab(monitor)
                        image = Image.frombytes("RGB", shot.size, shot.rgb)
                        image.thumbnail((1600, 1000))
                        out = io.BytesIO()
                        image.save(out, format="JPEG", quality=65)
                        frame = out.getvalue()
                        if len(frame) <= 2 * 1024 * 1024:
                            ws.send(frame)
                        next_frame = tick + 0.25
                    try:
                        message = ws.recv(timeout=0.02)
                    except TimeoutError:
                        continue
                    if isinstance(message, str):
                        data = json.loads(message)
                        if data.get("type") == "input" and request["mode"] == "control":
                            controller.apply(data.get("event"))
        finally:
            try:
                controller.release()
            finally:
                root.destroy()


def run_wayland_session(config, request):
    from websockets.sync.client import connect
    from .wayland_remote import WaylandCapture, WaylandError
    context = ssl.create_default_context(cafile=config.get("ca_file") or None)
    with connect(websocket_url(config["server_url"], request["id"]),
                 additional_headers={"Authorization": "Bearer " + config["credential"]},
                 ssl=context if config["server_url"].startswith("https:") else None,
                 max_size=2048, open_timeout=10) as ws:
        try:
            with WaylandCapture() as capture:
                next_frame = 0.0
                while True:
                    tick = time.monotonic()
                    if tick >= next_frame:
                        frame = capture.jpeg()
                        if len(frame) <= 2 * 1024 * 1024:
                            ws.send(frame)
                        next_frame = tick + 0.25
                    try:
                        message = ws.recv(timeout=0.02)
                    except TimeoutError:
                        continue
                    if isinstance(message, str):
                        data = json.loads(message)
                        if data.get("type") == "input" and request["mode"] == "control":
                            capture.apply(data.get("event"))
        except WaylandError as exc:
            log.warning("GNOME Wayland remote: %s", exc)
            ws.send(json.dumps({"type": "error", "code": exc.code}))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", required=True, type=Path)
    args = p.parse_args()
    logging.basicConfig(level=logging.WARNING, handlers=[logging.StreamHandler()])
    config = json.loads(args.config.read_text(encoding="utf-8"))
    url = check_url(config["server_url"], config.get("allow_local_http", False))
    from threading import Thread
    from .automation import worker
    Thread(target=worker, args=(config,), daemon=True).start()
    with httpx.Client(base_url=url, verify=config.get("ca_file") or True, timeout=15,
                      headers={"Authorization": "Bearer " + config["credential"]}) as client:
        while True:
            try:
                r = client.get("/api/v1/remote/requests")
                r.raise_for_status()
                for request in r.json():
                    run_session(config, request)
            except KeyboardInterrupt:
                return
            except Exception as exc:
                log.warning("Remote helper: %s", exc)
            time.sleep(2)


if __name__ == "__main__":
    from platformdirs import user_data_dir
    from .lock import agent_lock
    def stop_on_termination(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop_on_termination)
    with agent_lock(Path(user_data_dir("FactoryMonitor", appauthor=False)) / "remote.lock"):
        main()
