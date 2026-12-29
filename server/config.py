from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "sqlite:///.data/factorymonitor.db"
    data_dir: Path = Path(".data/server")
    server_file_root: Path | None = None
    enrollment_token: str = ""
    heartbeat_interval: int = 10
    device_timeout: int = 40
    max_file_bytes: int = 1024 * 1024 * 1024
    release_public_key: str = ""
    release_signing_key: str = ""
    client_source_dir: Path = Path(".")
    remote_session_seconds: int = 900
    remote_request_seconds: int = 120
    tls_certificate: str = ""
    allowed_hosts: str = ""
    dashboard_admin_ips: str = ""
