import argparse
import json
from pathlib import Path
import httpx
from .config import atomic_json, load_config


def provision(path):
    cfg = load_config()
    with httpx.Client(base_url=cfg.server_url, verify=cfg.ca_file or True, timeout=30,
                      headers={"Authorization": "Bearer " + cfg.credential}) as client:
        r = client.post("/api/v1/agents/remote-credential")
        r.raise_for_status()
    atomic_json(path, {"server_url": cfg.server_url, "credential": r.json()["credential"],
                       "ca_file": cfg.ca_file, "allow_local_http": cfg.allow_local_http})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, type=Path)
    provision(parser.parse_args().config)
