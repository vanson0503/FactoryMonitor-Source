#!/usr/bin/env bash
# Install OS dependencies from the bundled repository only.
fm_install_ubuntu_packages() {
  local src="$1" version="$2" expected repo work
  shift 2
  local -a packages=("$@") apt_options
  case "$version" in
    22.04) expected=16e6d6c431666626c775d4f22a0834adb7bbc20bd4127a48104936d91f4cad3e ;;
    26.04) expected=9d74b2a5ccc4f0a2046d334d83e125fb42a7e2d4d9dcc21722bb4e1b215e767c ;;
    *) echo "Unsupported Ubuntu release." >&2; return 1 ;;
  esac
  repo="$src/apt/ubuntu-$version-amd64"
  [ -f "$repo/SHA256SUMS" ] || { echo "Missing bundled Ubuntu repository: $repo" >&2; return 1; }
  printf '%s  %s\n' "$expected" "$repo/SHA256SUMS" | sha256sum --check --status || {
    echo "Bundled Ubuntu manifest SHA256 verification failed." >&2; return 1;
  }
  work="$(mktemp -d /var/tmp/factorymonitor-apt-XXXXXXXX)" || return 1
  if ! cp -a "$repo" "$work/repo" ||
     ! (cd "$work/repo" && sha256sum --check --status SHA256SUMS); then
    rm -rf -- "$work"
    echo "Bundled Ubuntu package SHA256 verification failed." >&2; return 1
  fi
  chmod 0755 "$work"
  chmod -R a+rX "$work/repo"
  mkdir -p "$work/lists/partial" "$work/cache/archives/partial"
  printf 'deb [trusted=yes] file:%s/repo ./\n' "$work" > "$work/sources.list"
  apt_options=(-o "Dir::Etc::sourcelist=$work/sources.list" -o 'Dir::Etc::sourceparts=-'
    -o "Dir::State::lists=$work/lists" -o "Dir::Cache::archives=$work/cache/archives"
    -o "Dir::Cache::pkgcache=$work/pkgcache.bin" -o "Dir::Cache::srcpkgcache=$work/srcpkgcache.bin"
    -o 'Acquire::Languages=none' -o 'APT::Get::List-Cleanup=false')
  if ! apt-get "${apt_options[@]}" update ||
     ! apt-get "${apt_options[@]}" -y --no-install-recommends --no-remove install "${packages[@]}"; then
    rm -rf -- "$work"
    echo "Could not install dependencies from the bundled Ubuntu repository." >&2; return 1
  fi
  rm -rf -- "$work"
}
