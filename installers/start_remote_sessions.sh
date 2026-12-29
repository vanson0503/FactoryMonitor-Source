#!/usr/bin/env bash
# Start the desktop helper in each currently active graphical login.
fm_start_remote_sessions() {
  local sid uid user rest type display home auth candidate
  while read -r sid uid user rest; do
    [[ "$sid" =~ ^[a-zA-Z0-9_-]+$ && "$uid" =~ ^[0-9]+$ ]] || continue
    [ "$(loginctl show-session "$sid" -p Active --value 2>/dev/null || true)" = yes ] || continue
    type="$(loginctl show-session "$sid" -p Type --value 2>/dev/null || true)"
    case "$type" in
      wayland)
        [ -S "/run/user/$uid/bus" ] || continue
        systemd-run --collect --unit="factorymonitor-remote-$uid" --uid="$user" \
          --property="BindsTo=session-$sid.scope" --property="After=session-$sid.scope" \
          --setenv="XDG_RUNTIME_DIR=/run/user/$uid" --setenv="DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$uid/bus" \
          --setenv="XDG_SESSION_TYPE=wayland" \
          /opt/factorymonitor/venv/bin/python /opt/factorymonitor/remote_launcher.py /etc/factorymonitor/remote.json || true
        ;;
      x11)
        display="$(loginctl show-session "$sid" -p Display --value)"
        [[ "$display" =~ ^:[0-9]+(\.[0-9]+)?$ ]] || continue
        home="$(getent passwd "$user" | cut -d: -f6)"
        auth=""
        for candidate in "$home/.Xauthority" "/run/user/$uid/gdm/Xauthority"; do
          if runuser -u "$user" -- test -r "$candidate"; then auth="$candidate"; break; fi
        done
        [ -n "$auth" ] || continue
        systemd-run --collect --unit="factorymonitor-remote-$uid" --uid="$user" \
          --property="BindsTo=session-$sid.scope" --property="After=session-$sid.scope" \
          --setenv="DISPLAY=$display" --setenv="XAUTHORITY=$auth" --setenv="XDG_SESSION_TYPE=x11" \
          /opt/factorymonitor/venv/bin/python /opt/factorymonitor/remote_launcher.py /etc/factorymonitor/remote.json || true
        ;;
    esac
  done < <(loginctl list-sessions --no-legend 2>/dev/null || true)
}
