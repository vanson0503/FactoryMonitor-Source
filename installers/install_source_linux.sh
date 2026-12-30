#!/usr/bin/env bash
set -euo pipefail
unset PYTHONHOME PYTHONPATH PYTHONPYCACHEPREFIX
kind="$1"
root="$2"
config_file="${3:-$root/factorymonitor.conf}"
case "$kind" in
  server) setup=setup_server.sh ;;
  client) setup=setup_linux_client.sh ;;
  *) echo "Unknown installation type" >&2; exit 1 ;;
esac
test -f "$config_file" || { echo "Missing factorymonitor.conf" >&2; exit 1; }
test -f "$root/installers/$setup" && test -d "$root/wheels" && test -d "$root/runtimes" || {
  echo "Copy the complete FactoryMonitor-Source directory." >&2; exit 1;
}
for file in client/main.py client/version.py client/supervisor.py client/remote_launcher.py client/hardware_guard.py client/uninstall-on-mismatch.sh shared/protocol.py server/app.py; do
  [ -s "$root/$file" ] || { echo "Source thiếu hoặc rỗng: $file" >&2; exit 1; }
done
if [ "$(id -u)" != 0 ]; then
  exec sudo bash "$root/installers/install_source_linux.sh" "$kind" "$root" "$config_file"
fi
# Installation runs as root. Keep Python from writing root-owned caches into the source folder.
export PYTHONDONTWRITEBYTECODE=1
command -v apt-get >/dev/null || { echo "Requires Ubuntu with apt-get" >&2; exit 1; }
command -v systemctl >/dev/null || { echo "Requires systemd" >&2; exit 1; }
if [ "$kind" = server ]; then expected=22.04; else expected=26.04; fi
if [ -r /etc/os-release ]; then
  . /etc/os-release
  if [ "${ID:-}" != ubuntu ] || [ "${VERSION_ID:-}" != "$expected" ]; then
    echo "$kind requires Ubuntu $expected; detected ${PRETTY_NAME:-unknown}." >&2; exit 1
  fi
else
  echo "Cannot identify Ubuntu release." >&2; exit 1
fi
[ "$(uname -m)" = x86_64 ] || { echo "Linux x86_64 required." >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive
exec bash "$root/installers/$setup" "$root" "$config_file"
