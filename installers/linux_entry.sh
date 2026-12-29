#!/usr/bin/env bash
set -euo pipefail
if [ "$(id -u)" != 0 ]; then
  exec sudo bash "$0" "$@"
fi
config_file="$(cd -- "$(dirname -- "$0")" && pwd)/factorymonitor.conf"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
sed '1,/^__PAYLOAD__$/d' "$0" | base64 -d > "$work/payload.tar.gz"
printf '%s  %s\n' '__PAYLOAD_SHA256__' "$work/payload.tar.gz" | sha256sum --check --status || {
  echo "Installer payload SHA256 verification failed." >&2; exit 1;
}
mkdir "$work/src"
tar -xzf "$work/payload.tar.gz" -C "$work/src"
bash "$work/src/installers/install_source_linux.sh" __KIND__ "$work/src" "$config_file"
exit 0
__PAYLOAD__
