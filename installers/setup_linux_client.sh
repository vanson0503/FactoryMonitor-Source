#!/usr/bin/env bash
set -euo pipefail
src="$1"
config_file="$2"
source "$src/installers/read_config.sh"
source "$src/installers/bundled_python.sh"
source "$src/installers/bundled_ubuntu.sh"
server="${FM_SERVER_URL:-}"
token="${FM_ENROLLMENT_TOKEN:-}"
fingerprint="${FM_CERT_SHA256:-}"
name="$(fm_read_device_name)"
if [ -z "$server" ]; then
  host="$(fm_config_value "$config_file" SERVER_HOST)"
  fm_valid_host "$host" || { echo "Set a valid SERVER_HOST in $config_file" >&2; exit 1; }
  port="$(fm_config_port "$config_file")" || exit 1
  server="https://$host:$port"
fi
[ -n "$token" ] || token="$(fm_config_value "$config_file" ENROLLMENT_TOKEN)"
[ -n "$fingerprint" ] || fingerprint="$(fm_config_value "$config_file" CA_SHA256)"
[[ "$token" =~ ^[0-9a-fA-F]{48}$ ]] || { echo "Set ENROLLMENT_TOKEN in $config_file" >&2; exit 1; }
[[ "${fingerprint//:/}" =~ ^[0-9a-fA-F]{64}$ ]] || { echo "Set CA_SHA256 in $config_file" >&2; exit 1; }
version=312
wheel="$src/wheels/client-remote/py$version-linux-x86_64"
test -d "$wheel" && compgen -G "$wheel/*.whl" >/dev/null || {
  echo "Missing client wheels for Python $version: $wheel" >&2; exit 1;
}
if [ -e /opt/factorymonitor/active.json ] || [ -e /opt/factorymonitor/venv ]; then
  if [ -e /etc/factorymonitor/server.env ] || [ -e /opt/factorymonitor-server ]; then
    echo "Máy này cũng có bản cài Server; không tự gỡ khi cài lại Client." >&2
    exit 1
  fi
  echo "Máy trạm đã cài Agent. Cài lại sẽ xóa Agent và cấu hình cũ trên máy trạm này."
  printf 'Nhập CAI_LAI để tiếp tục: '
  IFS= read -r reinstall_answer || exit 1
  [ "$reinstall_answer" = CAI_LAI ] || { echo "Đã hủy cài lại."; exit 1; }
  bash "$src/uninstall-linux.sh" --yes
fi
if ! dpkg -s libx11-6 libxtst6 libxrandr2 libxext6 libxrender1 libxft2 libfontconfig1 ca-certificates gstreamer1.0-tools gstreamer1.0-pipewire gstreamer1.0-plugins-base >/dev/null 2>&1; then
  fm_install_ubuntu_packages "$src" 26.04 libx11-6 libxtst6 libxrandr2 libxext6 libxrender1 libxft2 libfontconfig1 ca-certificates gstreamer1.0-tools gstreamer1.0-pipewire gstreamer1.0-plugins-base
fi
fm_python="$(fm_install_python "$src" /opt/factorymonitor/runtime/python)"
"$fm_python" -c 'import tkinter' || { echo "Bundled Tk cannot load; check X11 libraries." >&2; exit 1; }
echo "Using $fm_python for FactoryMonitor."
umask 022
install -d -m 0755 /opt/factorymonitor /etc/factorymonitor
install -d -m 0700 -o root -g root /var/lib/factorymonitor/agent
"$fm_python" -m venv /opt/factorymonitor/venv
py=/opt/factorymonitor/venv/bin/python
"$py" -m pip install --no-index --only-binary=:all: --find-links "$wheel" -r "$src/requirements/client-remote.txt"
"$py" "$src/scripts/bootstrap_ca.py" --server "$server" --fingerprint "$fingerprint" --output /etc/factorymonitor/ca.pem
install -m 0644 /etc/factorymonitor/ca.pem /usr/local/share/ca-certificates/factorymonitor.crt
update-ca-certificates
for key in MAIN_APP UPDATE_APP MAIN_WINDOW_TITLE MAIN_EXECUTABLE; do
  printf '%s=%s\n' "$key" "$(fm_config_value "$config_file" "$key")"
done > /etc/factorymonitor/apps.conf
awk '/^APP_[A-Z0-9_]+=/ {sub(/\r$/, ""); print}' "$config_file" >> /etc/factorymonitor/apps.conf
chmod 0644 /etc/factorymonitor/apps.conf
export FM_DATA_DIR=/var/lib/factorymonitor/agent
export FM_ENROLLMENT_TOKEN="$token"
cd "$src"
while true; do
  if "$py" -m scripts.check_device_name --name "$name" --server "$server" --ca /etc/factorymonitor/ca.pem; then
    break
  else
    result=$?
    [ "$result" = 3 ] || exit "$result"
    echo "Tên máy trạm đã tồn tại trên Server. Hãy nhập tên khác." >&2
    [ -t 0 ] || exit 1
    name="$(FM_DEVICE_NAME= fm_read_device_name)" || exit 1
  fi
done
"$py" -m client.installer --name "$name" --server "$server" --root / --ca /etc/factorymonitor/ca.pem
"$py" -m client.remote_setup --config /etc/factorymonitor/remote.json
"$py" "$src/scripts/prepare_agent.py" --install-dir /opt/factorymonitor
# The desktop helper runs as the logged-in user.
find /opt/factorymonitor/releases -type d -exec chmod a+rx {} +
find /opt/factorymonitor/releases -type f -name '*.py' -exec chmod a+r {} +
chmod a+r /opt/factorymonitor/remote_launcher.py /opt/factorymonitor/active.json
chown -R root:root /var/lib/factorymonitor/agent /opt/factorymonitor
chmod 0644 /etc/factorymonitor/remote.json
install -m 0644 "$src/deploy/factorymonitor-agent.service" /etc/systemd/system/factorymonitor-agent.service
sed -i 's|FM_DATA_DIR=/var/lib/factorymonitor$|FM_DATA_DIR=/var/lib/factorymonitor/agent|' /etc/systemd/system/factorymonitor-agent.service
install -d /etc/xdg/autostart
cat > /etc/xdg/autostart/factorymonitor-remote.desktop <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=FactoryMonitor Remote
Exec=/opt/factorymonitor/venv/bin/python /opt/factorymonitor/remote_launcher.py /etc/factorymonitor/remote.json
Terminal=false
X-GNOME-Autostart-enabled=true
DESKTOP
systemctl daemon-reload
systemctl enable --now factorymonitor-agent
source "$src/installers/start_remote_sessions.sh"
fm_start_remote_sessions
echo "Agent installed. Remote helper starts at graphical desktop login."
