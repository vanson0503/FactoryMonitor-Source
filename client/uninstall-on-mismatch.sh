#!/usr/bin/env bash
# Runs as a separate transient systemd unit after the hardware check fails.
set -euo pipefail
systemctl disable --now factorymonitor-agent.service || true
while read -r unit _; do
  [[ "$unit" =~ ^factorymonitor-remote-[0-9]+\.service$ ]] || continue
  systemctl stop "$unit" || true
done < <(systemctl list-units --all --plain --no-legend 'factorymonitor-remote-*.service' || true)
for proc in /proc/[0-9]*; do
  pid="${proc##*/}"
  [ -r "$proc/cmdline" ] || continue
  cmdline="$(tr '\0' ' ' < "$proc/cmdline" 2>/dev/null || true)"
  case "$cmdline" in
    *'/opt/factorymonitor/remote_launcher.py'*)
      kill -TERM "$pid" 2>/dev/null || true ;;
    *'-m client.remote_desktop'*)
      cwd="$(readlink "$proc/cwd" 2>/dev/null || true)"
      [[ "$cwd" == /opt/factorymonitor/releases/* ]] && kill -TERM "$pid" 2>/dev/null || true ;;
  esac
done
rm -f -- /etc/systemd/system/factorymonitor-agent.service
rm -f -- /etc/xdg/autostart/factorymonitor-remote.desktop
rm -f -- /usr/local/share/ca-certificates/factorymonitor.crt
rm -rf -- /opt/factorymonitor /var/lib/factorymonitor/agent
rm -f -- /etc/factorymonitor/apps.conf /etc/factorymonitor/remote.json /etc/factorymonitor/ca.pem
systemctl daemon-reload
if command -v update-ca-certificates >/dev/null; then update-ca-certificates; fi
echo "Đã gỡ Agent vì phần cứng không khớp với bản cài ban đầu."
rm -f -- "$0"
