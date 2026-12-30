import argparse
import getpass
import os
import platform
import secrets
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import httpx
from shared.protocol import VERSION, normalize_name
from .config import DeviceConfig, atomic_json, check_url, config_path, load_config
from .hardware_guard import hardware_snapshot


def fetch_release_key(url, ca, output):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    with httpx.Client(base_url=url, verify=ca or True, timeout=20) as client:
        response = client.get("/bootstrap/release-public.pem")
        if response.status_code == 404:
            return ""
        response.raise_for_status()
    key = serialization.load_pem_public_key(response.content)
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("Khóa release trên Server không hợp lệ")
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix('.tmp')
    temp.write_bytes(response.content)
    temp.replace(output)
    return str(output)


def install(name, server, enrollment, root, ca="", public_key="", allow_local=False):
    if platform.system() not in ("Windows", "Linux"):
        raise RuntimeError("Chỉ hỗ trợ Windows và Linux")
    url = check_url(server, allow_local)
    name = normalize_name(name)
    path = config_path()
    if not public_key:
        public_key = fetch_release_key(url, ca, path.parent / "release-public.pem")
    if path.exists():
        cfg = load_config()
        if cfg.server_url != url:
            raise ValueError("Server khác cấu hình hiện có; cần quy trình reset có chủ đích")
        if public_key and cfg.public_key != public_key:
            cfg.public_key = public_key
            atomic_json(path, cfg.model_dump())
    else:
        root = Path(root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        cfg = DeviceConfig(device_name=name, device_uuid=str(uuid4()), credential=secrets.token_urlsafe(32),
                           server_url=url, agent_version=VERSION, installed_at=datetime.now(timezone.utc).isoformat(),
                           allowed_root=str(root), ca_file=ca, public_key=public_key, allow_local_http=allow_local,
                           hardware_identity=hardware_snapshot())
        # Persist before registration so a network retry preserves the same UUID and credential.
        atomic_json(path, cfg.model_dump())
    headers = {"X-Enrollment-Token": enrollment}
    body = dict(device_uuid=cfg.device_uuid, device_name=cfg.device_name, credential=cfg.credential)
    with httpx.Client(base_url=url, verify=cfg.ca_file or True, timeout=20) as client:
        check = client.post("/api/v1/agents/name-check", json=body, headers=headers)
        check.raise_for_status()
        if not check.json()["available"]:
            raise ValueError("Tên đã tồn tại. Dùng --rename-pending để đổi tên trước khi đăng ký lại.")
        response = client.post("/api/v1/agents/register", json=body, headers=headers)
        if response.status_code == 409:
            raise ValueError("Tên đã tồn tại. Dùng --rename-pending để đổi tên trước khi đăng ký lại.")
        response.raise_for_status()
    cfg.device_name = response.json()["name"]
    cfg.registered = True
    atomic_json(path, cfg.model_dump())
    return response.json()


def main():
    parser = argparse.ArgumentParser(description="Đăng ký FactoryMonitor Agent")
    parser.add_argument("--name")
    parser.add_argument("--server", required=True)
    parser.add_argument("--root", required=True, help="Thư mục cho phép truyền file")
    parser.add_argument("--ca", default="")
    parser.add_argument("--public-key", default="")
    parser.add_argument("--allow-local-http", action="store_true")
    parser.add_argument("--rename-pending", action="store_true")
    args = parser.parse_args()
    if args.rename_pending:
        cfg = load_config()
        if cfg.registered:
            parser.error("Thiết bị đã đăng ký; đổi tên trên Dashboard")
        cfg.device_name = normalize_name(args.name or input("Tên mới: "))
        atomic_json(config_path(), cfg.model_dump())
    name = args.name or input("Tên máy trạm: ")
    token = os.environ.get("FM_ENROLLMENT_TOKEN") or getpass.getpass("Mã cấp phép: ")
    try:
        print(install(name, args.server, token, args.root, args.ca, args.public_key, args.allow_local_http))
    except (ValueError, httpx.HTTPError, RuntimeError) as exc:
        parser.exit(1, f"Đăng ký thất bại: {exc}\n")


if __name__ == "__main__":
    main()
