#!/usr/bin/env bash
# Stop or remove FactoryMonitor on this Linux machine.
set -euo pipefail

usage() {
  echo "Dùng: sudo bash uninstall-linux.sh [--stop | --yes | --help]"
  echo "  --stop  Dừng dịch vụ và tiến trình FactoryMonitor."
  echo "  --yes   Gỡ và xóa dữ liệu FactoryMonitor không hỏi lại."
  echo "  Không tham số sẽ hỏi xác nhận trước khi gỡ."
}

mode=uninstall
case "${1:-}" in
  "") ;;
  --stop) mode=stop ;;
  --yes) mode=purge ;;
  --help|-h) usage; exit 0 ;;
  *) usage >&2; exit 2 ;;
esac
[ "$#" -le 1 ] || { usage >&2; exit 2; }
if [ "$(id -u)" != 0 ]; then exec sudo bash "$0" "${@}"; fi
command -v systemctl >/dev/null && systemctl show --property=Version --value >/dev/null || {
  echo "Không kết nối được systemd. Chưa thực hiện gỡ." >&2; exit 1;
}

if [ "$mode" = uninstall ]; then
  echo "Sẽ xóa chương trình, cấu hình, file và cơ sở dữ liệu FactoryMonitor trên máy này."
  printf 'Nhập XOA để tiếp tục: '
  IFS= read -r answer || exit 1
  [ "$answer" = XOA ] || { echo "Đã hủy."; exit 1; }
fi

is_factorymonitor_process() {
  local pid="$1" cwd arg i executable
  local -a argv=()
  [ -r "/proc/$pid/cmdline" ] || return 1
  mapfile -d '' -t argv < "/proc/$pid/cmdline" 2>/dev/null || return 1
  executable="${argv[0]:-}"
  case "${executable##*/}" in
    python|python[0-9]*|uvicorn) ;;
    *) return 1 ;;
  esac
  case "${argv[1]:-}" in
    /opt/factorymonitor/supervisor.py|/opt/factorymonitor/remote_launcher.py) return 0 ;;
  esac
  cwd="$(readlink "/proc/$pid/cwd" 2>/dev/null || true)"
  for ((i=0; i+1<${#argv[@]}; i++)); do
    [ "${argv[i]}" = -m ] || continue
    case "${argv[i+1]}:$cwd" in
      client.main:/opt/factorymonitor/releases/*|client.remote_desktop:/opt/factorymonitor/releases/*) return 0 ;;
      uvicorn:/opt/factorymonitor-server|uvicorn:/opt/factorymonitor-server/*)
        for arg in "${argv[@]}"; do [ "$arg" != server.app:app ] || return 0; done ;;
    esac
  done
  return 1
}

stop_all() {
  local unit proc pid attempt
  for unit in factorymonitor-agent.service factorymonitor-server.service; do
    if systemctl cat "$unit" >/dev/null 2>&1; then systemctl stop "$unit"; fi
  done
  while read -r unit _; do
    [[ "$unit" =~ ^factorymonitor-remote-[0-9]+\.service$ ]] || continue
    systemctl stop "$unit"
  done < <(systemctl list-units --all --plain --no-legend 'factorymonitor-remote-*.service' || true)
  # Desktop autostart processes can run outside systemd service cgroups.
  for attempt in {1..10}; do
    local found=0
    for proc in /proc/[0-9]*; do
      pid="${proc##*/}"
      if is_factorymonitor_process "$pid"; then
        found=1
        if [ "$attempt" -lt 8 ]; then kill -TERM "$pid" 2>/dev/null || true
        else kill -KILL "$pid" 2>/dev/null || true; fi
      fi
    done
    [ "$found" = 1 ] || break
    sleep 1
  done
  for proc in /proc/[0-9]*; do
    if is_factorymonitor_process "${proc##*/}"; then
      echo "Không dừng được tiến trình FactoryMonitor." >&2; return 1
    fi
  done
}

stop_all
if [ "$mode" = stop ]; then echo "Đã dừng FactoryMonitor."; exit 0; fi

if [ -f /etc/factorymonitor/server.env ]; then
  command -v psql >/dev/null && id postgres >/dev/null 2>&1 || {
    echo "Không tìm thấy PostgreSQL để xóa cơ sở dữ liệu." >&2; exit 1;
  }
  systemctl start postgresql
  pg_query() { runuser -u postgres -- psql -X -v ON_ERROR_STOP=1 -d postgres -Atqc "$1"; }
  owner="$(pg_query "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='factorymonitor'")"
  if [ -n "$owner" ] && [ "$owner" != factorymonitor ]; then
    echo "Cơ sở dữ liệu factorymonitor có chủ sở hữu khác. Dừng để tránh xóa nhầm." >&2; exit 1
  fi
  if [ "$owner" = factorymonitor ]; then pg_query 'DROP DATABASE factorymonitor WITH (FORCE)'; fi
  pg_query "DROP ROLE IF EXISTS factorymonitor"
elif [ -e /opt/factorymonitor-server ]; then
  echo "Thiếu server.env. Giữ nguyên PostgreSQL để tránh xóa nhầm dữ liệu có sẵn." >&2
fi

for unit in factorymonitor-agent.service factorymonitor-server.service; do
  if systemctl cat "$unit" >/dev/null 2>&1; then systemctl disable "$unit"; fi
done
rm -f -- /etc/systemd/system/factorymonitor-agent.service /etc/systemd/system/factorymonitor-server.service
rm -f -- /etc/xdg/autostart/factorymonitor-remote.desktop /usr/local/share/ca-certificates/factorymonitor.crt
rm -rf -- /opt/factorymonitor /opt/factorymonitor-server /var/lib/factorymonitor /var/lib/factorymonitor-server /etc/factorymonitor
systemctl daemon-reload
if command -v update-ca-certificates >/dev/null; then update-ca-certificates; fi
if entry="$(getent passwd factorymonitor)"; then
  IFS=: read -r _ _ uid _ _ home shell <<< "$entry"
  if [[ "$uid" =~ ^[0-9]+$ ]] && [ "$uid" -lt 1000 ] && [ "$home" = /var/lib/factorymonitor-server ] && [ "$shell" = /usr/sbin/nologin ]; then
    userdel factorymonitor
  fi
fi
echo "Đã gỡ FactoryMonitor và xóa dữ liệu trên máy này."
