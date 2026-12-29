#!/usr/bin/env bash
# Run from a terminal in the workstation's logged-in desktop, without sudo.
set -u
echo '=== FactoryMonitor Remote ==='
printf 'Desktop session: %s\n' "${XDG_SESSION_TYPE:-unknown}"
printf 'DISPLAY: %s\n' "${DISPLAY:-unset}"
printf 'WAYLAND_DISPLAY: %s\n' "${WAYLAND_DISPLAY:-unset}"
printf 'Agent service: '
systemctl is-active factorymonitor-agent 2>/dev/null || true
echo 'Login sessions'
loginctl list-sessions --no-legend 2>/dev/null || true
echo 'Remote helper processes'
pgrep -a -u "$(id -u)" -f 'client[.]remote_desktop|/opt/factorymonitor/remote_launcher[.]py' || echo 'No helper for this user.'
if [ -r /etc/factorymonitor/remote.json ]; then
  echo 'Remote configuration: readable'
else
  echo 'Remote configuration: missing or unreadable'
fi
case "${XDG_SESSION_TYPE:-}" in
  wayland)
    echo 'GNOME Wayland checks'
    if [ -x /opt/factorymonitor/venv/bin/python ]; then
      /opt/factorymonitor/venv/bin/python -c 'import dbus_next; print("dbus-next: OK")' 2>&1 || echo 'dbus-next: missing'
    else
      echo 'Client Python: missing'
    fi
    for element in pipewiresrc videoconvert videoscale; do
      if command -v gst-inspect-1.0 >/dev/null && gst-inspect-1.0 "$element" >/dev/null 2>&1; then
        echo "GStreamer $element: OK"
      else
        echo "GStreamer $element: missing"
      fi
    done
    for service in org.gnome.Mutter.RemoteDesktop org.gnome.Mutter.ScreenCast; do
      if busctl --user status "$service" >/dev/null 2>&1; then
        echo "$service: available"
      else
        echo "$service: unavailable"
      fi
    done
    if [ -f /opt/factorymonitor/active.json ]; then
      /opt/factorymonitor/venv/bin/python - <<'PY'
import json
from pathlib import Path
root = Path("/opt/factorymonitor")
release = (root / json.loads((root / "active.json").read_text())["release"]).resolve()
if release.is_relative_to((root / "releases").resolve()):
    print((release / "client/version.py").read_text().strip())
PY
    fi
    ;;
  x11)
    if [ -x /opt/factorymonitor/venv/bin/python ] && [ -n "${DISPLAY:-}" ]; then
      /opt/factorymonitor/venv/bin/python - <<'PY'
try:
    import mss
    import pyautogui
    import tkinter
    with mss.mss() as capture:
        capture.grab({"left": 0, "top": 0, "width": 1, "height": 1})
    print("X11 screen capture and input libraries: OK")
except Exception as exc:
    print(f"X11 check failed: {type(exc).__name__}: {exc}")
PY
    else
      echo 'Installed Python or DISPLAY is missing.'
    fi
    ;;
  *) echo 'Run this in a terminal inside the graphical desktop as the logged-in user.' ;;
esac
