#!/usr/bin/env bash
set -euo pipefail
src="$1"
config_file="$2"
source "$src/installers/read_config.sh"
source "$src/installers/bundled_python.sh"
source "$src/installers/bundled_ubuntu.sh"
test ! -e /etc/factorymonitor/server.env || { echo "Server already installed; refusing to overwrite"; exit 1; }
test ! -e /opt/factorymonitor-server/venv || { echo "Existing server venv; inspect previous installation first." >&2; exit 1; }
fm_python="$(fm_install_python "$src" /opt/factorymonitor-server/runtime/python)"
echo "Using $fm_python for FactoryMonitor."
host="${FM_SERVER_HOST:-}"
[ -n "$host" ] || host="$(fm_config_value "$config_file" SERVER_HOST)"
port="$(fm_config_port "$config_file")" || exit 1
if [ -z "$host" ]; then
  host="$("$fm_python" "$src/scripts/detect_server_ip.py")" || { echo "Set SERVER_HOST in $config_file" >&2; exit 1; }
  echo "Detected Server IP: $host"
fi
fm_valid_host "$host" || { echo "Set a valid SERVER_HOST in $config_file" >&2; exit 1; }
version=312
wheel="$src/wheels/server/py$version-linux-x86_64"
test -d "$wheel" && compgen -G "$wheel/*.whl" >/dev/null || {
  echo "Missing server wheels for Python $version: $wheel" >&2; exit 1;
}
for item in server shared client migrations requirements scripts deploy alembic.ini pyproject.toml; do
  test -e "$src/$item" || { echo "Missing source: $item" >&2; exit 1; }
done
if ! dpkg -s postgresql openssl ca-certificates >/dev/null 2>&1; then
  fm_install_ubuntu_packages "$src" 22.04 postgresql openssl ca-certificates
fi
systemctl enable --now postgresql
existing="$(runuser -u postgres -- psql -v ON_ERROR_STOP=1 -tAc "SELECT 1 FROM pg_roles WHERE rolname='factorymonitor' UNION ALL SELECT 1 FROM pg_database WHERE datname='factorymonitor'")" || {
  echo "Cannot inspect PostgreSQL; check the service and local authentication." >&2; exit 1;
}
if [ -n "$existing" ]; then
  echo "PostgreSQL role or database already exists; refusing to overwrite." >&2; exit 1
fi
umask 022
id factorymonitor >/dev/null 2>&1 || useradd --system --home /var/lib/factorymonitor-server --shell /usr/sbin/nologin factorymonitor
install -d -m 0755 /opt/factorymonitor-server /etc/factorymonitor
install -d -m 0750 -o factorymonitor -g factorymonitor /var/lib/factorymonitor-server
install -d -m 0750 -o factorymonitor -g factorymonitor /var/lib/factorymonitor-server/files
for item in server shared client migrations requirements scripts deploy alembic.ini pyproject.toml; do
  cp -a "$src/$item" /opt/factorymonitor-server/
  chown -R root:factorymonitor "/opt/factorymonitor-server/$item"
  chmod -R g+rX,g-w,o-w "/opt/factorymonitor-server/$item"
done
"$fm_python" "$src/scripts/prepare_client_runtime.py" --source "$src" --target /opt/factorymonitor-server/client-runtime-bundle
chown -R root:factorymonitor /opt/factorymonitor-server/client-runtime-bundle
chmod -R g+rX,o-rwx /opt/factorymonitor-server/client-runtime-bundle
"$fm_python" -m venv /opt/factorymonitor-server/venv
py=/opt/factorymonitor-server/venv/bin/python
"$py" -m pip install --no-index --only-binary=:all: --find-links "$wheel" -r /opt/factorymonitor-server/requirements/server.txt
cd /opt/factorymonitor-server
runuser -u factorymonitor -- "$py" -c 'import fastapi, uvicorn, psycopg, sqlalchemy, cryptography'
export FM_DB_PASSWORD="$(openssl rand -hex 24)"
export FM_SETUP_TOKEN="$(openssl rand -hex 24)"
runuser -u postgres -- psql -v ON_ERROR_STOP=1 <<SQL
CREATE ROLE factorymonitor LOGIN PASSWORD '${FM_DB_PASSWORD}';
CREATE DATABASE factorymonitor OWNER factorymonitor;
SQL
(umask 077; "$py" /opt/factorymonitor-server/scripts/create_server_config.py --host "$host" --config-dir /etc/factorymonitor)
chown root:factorymonitor /etc/factorymonitor/server.key /etc/factorymonitor/server.env
chown root:factorymonitor /etc/factorymonitor/release.key
chmod 0640 /etc/factorymonitor/release.key
export DATABASE_URL="postgresql+psycopg://factorymonitor:${FM_DB_PASSWORD}@localhost/factorymonitor"
export DATA_DIR=/var/lib/factorymonitor-server
"$py" -m alembic upgrade head
bind_capability=""
if (( port < 1024 )); then bind_capability="AmbientCapabilities=CAP_NET_BIND_SERVICE"; fi
cat > /etc/systemd/system/factorymonitor-server.service <<UNIT
[Unit]
Description=FactoryMonitor Server
After=network-online.target postgresql.service
Wants=network-online.target
[Service]
User=factorymonitor
Group=factorymonitor
WorkingDirectory=/opt/factorymonitor-server
EnvironmentFile=/etc/factorymonitor/server.env
ExecStart=/opt/factorymonitor-server/venv/bin/python -m uvicorn server.app:app --host 0.0.0.0 --port $port --ssl-keyfile /etc/factorymonitor/server.key --ssl-certfile /etc/factorymonitor/server.crt --ws-max-size 2097152
Restart=always
RestartSec=5
NoNewPrivileges=true
${bind_capability}
PrivateTmp=true
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now factorymonitor-server
"$py" /opt/factorymonitor-server/scripts/wait_server.py --host "$host" --port "$port" --ca /etc/factorymonitor/ca.pem || {
  echo "Server HTTPS did not become ready. Check: journalctl -u factorymonitor-server -n 100" >&2
  exit 1
}
fingerprint="$(openssl x509 -in /etc/factorymonitor/ca.pem -noout -fingerprint -sha256)"
if "$py" /opt/factorymonitor-server/scripts/fill_install_config.py --config "$config_file" --host "$host" --port "$port" --fingerprint "${fingerprint#*=}"; then
  echo "Updated $config_file with client enrollment settings."
else
  echo "Could not update $config_file; fill SERVER_HOST, PORT, CA_SHA256 and ENROLLMENT_TOKEN from the output below." >&2
fi
echo "Server: https://$host:$port"
echo "ENROLLMENT_TOKEN=$FM_SETUP_TOKEN"
echo "Certificate SHA256:"
openssl x509 -in /etc/factorymonitor/ca.pem -noout -fingerprint -sha256
echo "Keep the enrollment token and fingerprint for workstation installation."
