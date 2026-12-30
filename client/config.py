import json
import os
from pathlib import Path
from platformdirs import user_data_dir
from pydantic import BaseModel, Field


def data_dir():
    return Path(os.environ.get("FM_DATA_DIR", user_data_dir("FactoryMonitor", appauthor=False)))


class DeviceConfig(BaseModel):
    device_name: str
    device_uuid: str
    credential: str
    server_url: str
    agent_version: str
    installed_at: str
    allowed_root: str
    ca_file: str = ""
    public_key: str = ""
    allow_local_http: bool = False
    registered: bool = False
    hardware_identity: dict = Field(default_factory=dict)


def config_path():
    return data_dir() / "config" / "device.json"


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as f:
        os.chmod(temp, 0o600)
        json.dump(data, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(path)


def load_config():
    return DeviceConfig.model_validate_json(config_path().read_text(encoding="utf-8"))


def check_url(url, allow_local=False):
    from urllib.parse import urlsplit
    p = urlsplit(url)
    if p.username or p.password or p.query or p.fragment or not p.hostname:
        raise ValueError("Server URL không hợp lệ")
    if p.scheme != "https" and not (allow_local and p.scheme == "http" and p.hostname in ("localhost", "127.0.0.1", "::1")):
        raise ValueError("Server phải dùng HTTPS (HTTP chỉ dành cho localhost khi bật tùy chọn)")
    return url.rstrip("/")
