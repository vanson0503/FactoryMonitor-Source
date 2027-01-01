#!/usr/bin/env bash
# Update application code on an existing FactoryMonitor Server.
set -euo pipefail

if [ "$(id -u)" != 0 ]; then
  exec sudo bash "$0" "$@"
fi

source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
target=/opt/factorymonitor-server
service=factorymonitor-server
directories=(server client shared)

if [ ! -x "$target/venv/bin/python" ] || [ ! -f /etc/factorymonitor/server.env ]; then
  echo "Không tìm thấy Server FactoryMonitor đã cài." >&2
  exit 1
fi
if [ "$source_dir" = "$target" ] || [[ "$source_dir" == "$target/"* ]]; then
  echo "Hãy chạy script từ thư mục source mới bên ngoài thư mục cài đặt." >&2
  exit 1
fi
for file in server/app.py client/version.py shared/protocol.py; do
  [ -f "$source_dir/$file" ] || { echo "Thiếu $file trong source mới." >&2; exit 1; }
done

stage="$(mktemp -d "$target/.update-XXXXXXXX")"
backup="$(mktemp /var/backups/factorymonitor-code-XXXXXXXX.tar.gz)"
keep_stage=0
cleanup() {
  if [ "$keep_stage" = 0 ]; then rm -rf -- "$stage"; fi
}
trap cleanup EXIT

for dir in "${directories[@]}"; do
  mkdir "$stage/$dir"
  tar -C "$source_dir/$dir" --exclude='__pycache__' --exclude='*.pyc' -cf - . |
    tar -C "$stage/$dir" -xf -
  if [ "$dir" = server ] && [ ! -f "$stage/server/time_sync.ini" ] && [ -f "$target/server/time_sync.ini" ]; then
    cp -- "$target/server/time_sync.ini" "$stage/server/time_sync.ini"
  fi
  chown -R root:factorymonitor "$stage/$dir"
  chmod -R u=rwX,g=rX,o=rX "$stage/$dir"
done
"$target/venv/bin/python" -m compileall -q "$stage"
find "$stage" -type d -name __pycache__ -prune -exec rm -rf -- {} +
tar -czf "$backup" -C "$target" "${directories[@]}"
chmod 0600 "$backup"
mkdir "$stage/previous"

rollback() {
  trap - ERR
  echo "Cập nhật thất bại. Đang khôi phục mã cũ." >&2
  systemctl stop "$service" || true
  for dir in "${directories[@]}"; do
    if [ -d "$stage/previous/$dir" ]; then
      if [ -e "$target/$dir" ]; then mv -- "$target/$dir" "$stage/failed-$dir"; fi
      mv -- "$stage/previous/$dir" "$target/$dir"
    fi
  done
  systemctl start "$service" || true
  keep_stage=0
  echo "Bản sao lưu mã cũ nằm tại $backup" >&2
}
trap rollback ERR
keep_stage=1
systemctl stop "$service"
for dir in "${directories[@]}"; do
  mv -- "$target/$dir" "$stage/previous/$dir"
  mv -- "$stage/$dir" "$target/$dir"
done
systemctl start "$service"
sleep 5
systemctl is-active --quiet "$service"
trap - ERR
keep_stage=0
echo "Đã cập nhật Server. Sao lưu mã cũ ở $backup"
echo "Phiên bản Client trong Server"
cat "$target/client/version.py"
echo "Mở Dashboard, vào Cập nhật và bấm Cập nhật phiên bản Client."
