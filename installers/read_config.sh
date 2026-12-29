#!/usr/bin/env bash
# Read values as data; never execute the configuration file.
fm_config_value() {
  local file="$1" key="$2"
  [ -f "$file" ] || return 0
  awk -v wanted="$key" '
    /^[[:space:]]*#/ { next }
    index($0, "=") {
      name=substr($0,1,index($0,"=")-1); value=substr($0,index($0,"=")+1)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", name)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", value)
      if (name == wanted) { print value; exit }
    }' "$file"
}
fm_valid_host() {
  [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$ ]]
}
fm_config_port() {
  local value
  value="$(fm_config_value "$1" PORT)"
  [ -n "$value" ] || value=8888
  if ! [[ "$value" =~ ^[0-9]{1,5}$ ]] || (( 10#$value < 1 || 10#$value > 65535 )); then
    echo "Set PORT to a number from 1 to 65535 in $1" >&2
    return 1
  fi
  printf '%d\n' "$((10#$value))"
}
fm_read_device_name() {
  local LC_ALL=C name="${FM_DEVICE_NAME:-}" default
  default="$(hostname -s 2>/dev/null || uname -n)"
  default="${default%%.*}"
  if [ -z "$name" ] && [ -t 0 ]; then
    while true; do
      printf 'Nhập tên máy trạm [%s]: ' "$default" >&2
      IFS= read -r name || return 1
      name="${name:-$default}"
      if [[ "$name" =~ ^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$ ]]; then break; fi
      printf 'Tên gồm 1–63 chữ ASCII, số, dấu - hoặc _, bắt đầu bằng chữ hoặc số.\n' >&2
    done
  fi
  name="${name:-$default}"
  [[ "$name" =~ ^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$ ]] || {
    echo "Tên máy trạm không hợp lệ. Đặt FM_DEVICE_NAME hoặc nhập tên khi cài." >&2
    return 1
  }
  printf '%s\n' "$name"
}
