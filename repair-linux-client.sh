#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [ "$(id -u)" != 0 ]; then
  exec sudo bash "$root/repair-linux-client.sh"
fi
py=/opt/factorymonitor/venv/bin/python
test -x "$py" || { echo "Không tìm thấy Python của FactoryMonitor." >&2; exit 1; }
exec "$py" -B "$root/scripts/repair_linux_client.py"
