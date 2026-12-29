"""Move the local demo agent to the current demo port, preserving its identity."""
import argparse
from pathlib import Path

from client.config import atomic_json, DeviceConfig


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", required=True, type=Path)
    directory = parser.parse_args().directory.resolve()
    if directory.name != "live-demo":
        parser.error("Expected the live-demo directory")
    config = directory / "agent/config/device.json"
    if config.exists():
        device = DeviceConfig.model_validate_json(config.read_text(encoding="utf-8"))
        if device.allow_local_http and device.server_url == "http://127.0.0.1:8000":
            device.server_url = "http://127.0.0.1:8888"
            atomic_json(config, device.model_dump())


if __name__ == "__main__":
    main()
