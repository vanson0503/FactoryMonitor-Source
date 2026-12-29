KEYS = frozenset(
    list("abcdefghijklmnopqrstuvwxyz0123456789") +
    ["enter", "tab", "esc", "backspace", "delete", "space", "up", "down", "left", "right",
     "home", "end", "pageup", "pagedown", "insert", "shift", "ctrl", "alt", "win",
     "capslock", "numlock", "-", "=", "[", "]", "\\", ";", "'", ",", ".", "/"] +
    [f"f{i}" for i in range(1, 13)])

REMOTE_ERRORS = {
    "wayland_unavailable": "Không mở được phiên GNOME Remote Desktop. Kiểm tra phiên GNOME đã đăng nhập, mở khóa và dịch vụ Mutter.",
    "capture_failed": "Không thu được hình qua PipeWire. Kiểm tra gói GStreamer và dịch vụ PipeWire trên máy trạm.",
    "input_failed": "Không gửi được chuột hoặc bàn phím tới phiên GNOME.",
}


def validate_event(event):
    if not isinstance(event, dict):
        return None
    kind = event.get("type")
    if kind == "release":
        return {"type": "release"}
    if kind in ("move", "down", "up", "scroll"):
        x, y = event.get("x"), event.get("y")
        if type(x) not in (int, float) or type(y) not in (int, float) or not (0 <= x <= 1 and 0 <= y <= 1):
            return None
        result = {"type": kind, "x": x, "y": y}
        if kind in ("down", "up"):
            if event.get("button") not in ("left", "right", "middle"):
                return None
            result["button"] = event["button"]
        if kind == "scroll":
            if type(event.get("delta")) is not int or not -5 <= event["delta"] <= 5:
                return None
            result["delta"] = event["delta"]
        return result
    if kind in ("keydown", "keyup") and event.get("key") in KEYS:
        return {"type": kind, "key": event["key"]}
    return None
