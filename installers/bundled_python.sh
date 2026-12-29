#!/usr/bin/env bash
# Install the pinned, relocatable runtime without using the system Python.
fm_install_python() {
  local src="$1" target="$2" archive digest tmp parent
  archive="$src/runtimes/cpython-3.12.16+20261211-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
  digest=cd332a11067f6b347839bc5f88a350b0bc00437a1e1db7629d66e03a7d4fba56
  [ "$(uname -m)" = x86_64 ] || { echo "FactoryMonitor requires Linux x86_64." >&2; return 1; }
  [ -f "$archive" ] || { echo "Missing bundled Python: $archive" >&2; return 1; }
  printf '%s  %s\n' "$digest" "$archive" | sha256sum --check --status || {
    echo "Bundled Python SHA256 verification failed." >&2; return 1;
  }
  if [ -e "$target" ]; then
    if [ -f "$target/.factorymonitor-runtime-sha256" ] &&
       [ "$(cat "$target/.factorymonitor-runtime-sha256")" = "$digest" ] &&
       "$target/bin/python3.12" -c 'import sys; assert sys.version_info[:3] == (3,12,16)' >&2; then
      printf '%s\n' "$target/bin/python3.12"
      return 0
    fi
    echo "Unexpected runtime at $target; refusing to overwrite." >&2; return 1
  fi
  parent="$(dirname "$target")"
  install -d -m 0755 "$parent" || return 1
  tmp="$(mktemp -d "$parent/.python-XXXXXXXX")" || return 1
  if ! tar -xzf "$archive" -C "$tmp" --strip-components=1 ||
     ! "$tmp/bin/python3.12" -c 'import sys,ssl,sqlite3,venv,ensurepip; assert sys.version_info[:3] == (3,12,16)' >&2; then
    rm -rf -- "$tmp"
    echo "Cannot run bundled Python on this system." >&2; return 1
  fi
  printf '%s\n' "$digest" > "$tmp/.factorymonitor-runtime-sha256" || { rm -rf -- "$tmp"; return 1; }
  chmod 0755 "$tmp" || { rm -rf -- "$tmp"; return 1; }
  mv -T -- "$tmp" "$target" || { rm -rf -- "$tmp"; return 1; }
  printf '%s\n' "$target/bin/python3.12"
}
