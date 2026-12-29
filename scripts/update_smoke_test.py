"""Exercise signed update and rollback over real HTTP in an isolated installation."""
import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def wait_for(fn, seconds=35):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            value = fn()
            if value:
                return value
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise AssertionError("Hết thời gian chờ")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", default="", help="Edge/Chromium path to test the publish button")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="fm-update-") as tmp:
        root = Path(tmp)
        key = Ed25519PrivateKey.generate()
        private, public = root / "private.pem", root / "public.pem"
        private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
        public.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                         serialization.PublicFormat.SubjectPublicKeyInfo))
        source = root / "source"
        for folder in ("client", "shared"):
            shutil.copytree(folder, source / folder, ignore=shutil.ignore_patterns("__pycache__"))
        os.environ.update(DATABASE_URL=f"sqlite:///{root / 'server.db'}", DATA_DIR=str(root / "server"),
                          ENROLLMENT_TOKEN="update-smoke-enrollment", COOKIE_SECURE="false",
                          RELEASE_PUBLIC_KEY=str(public), RELEASE_SIGNING_KEY=str(private),
                          CLIENT_SOURCE_DIR=str(source), FM_DATA_DIR=str(root / "agent"),
                          HEARTBEAT_INTERVAL="1", DEVICE_TIMEOUT="2")
        python = sys.executable
        subprocess.run([python, "-m", "alembic", "upgrade", "head"], check=True)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        server = subprocess.Popen([python, "-m", "uvicorn", "server.app:app", "--host", "127.0.0.1",
                                   "--port", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        supervisor = None
        install = root / "install"
        try:
            wait_for(lambda: httpx.get(url + "/health", timeout=1).is_success)
            from client.installer import install as register
            register("UPDATE-SMOKE", url, "update-smoke-enrollment", root / "files",
                     allow_local=True)
            from client.config import load_config
            assert Path(load_config().public_key).read_bytes() == public.read_bytes()
            subprocess.run([python, "scripts/prepare_agent.py", "--install-dir", str(install)], check=True)
            supervisor = subprocess.Popen([python, str(install / "supervisor.py"), str(install)],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with httpx.Client(base_url=url) as c:
                headers = {}
                def device():
                    items = c.get("/api/v1/devices", headers=headers).json()
                    return items[0] if items and items[0]["online"] else None
                device_id = wait_for(device)["id"]

                def publish(version, broken=False, via_browser=False):
                    (source / "client/version.py").write_text(f'VERSION = "{version}"\n', encoding="utf-8")
                    if broken:
                        (source / "client/main.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
                    else:
                        shutil.copy2("client/main.py", source / "client/main.py")
                    if via_browser:
                        from playwright.sync_api import sync_playwright
                        with sync_playwright() as playwright:
                            browser = playwright.chromium.launch(headless=True, executable_path=args.browser)
                            page = browser.new_page()
                            errors = []
                            page.on("pageerror", lambda error: errors.append(str(error)))
                            page.goto(url)
                            page.locator('nav [data-tab="updates"]').click()
                            page.locator("#sourceVersion").filter(has_text="v" + version).wait_for()
                            page.locator("#publishLocal").click()
                            page.locator("#releaseList").get_by_text("v" + version).wait_for()
                            assert not errors, errors
                            browser.close()
                        return next(row["id"] for row in c.get("/api/v1/releases").json()
                                    if row["version"] == version)
                    r = c.post("/api/v1/releases/publish-local", headers=headers)
                    r.raise_for_status()
                    assert r.json()["version"] == version
                    return r.json()["release_ids"][0]

                def wait_job(release_id):
                    return wait_for(lambda: next((j["id"] for j in c.get("/api/v1/updates").json()
                                                  if j["device_id"] == device_id and j["release_id"] == release_id), None))

                def status(job, expected):
                    jobs = c.get("/api/v1/updates", headers=headers).json()
                    row = next((j for j in jobs if j["id"] == job), None)
                    if row and row["status"] in ("failed", "rolled_back") and row["status"] != expected:
                        raise AssertionError(row)
                    return row and row["status"] == expected

                good = wait_job(publish("1.2.0", via_browser=bool(args.browser)))
                wait_for(lambda: status(good, "completed"))
                wait_for(lambda: device() and device()["agent_version"] == "1.2.0")
                bad = wait_job(publish("1.3.0", broken=True))
                wait_for(lambda: status(bad, "rolled_back"))
                wait_for(lambda: device() and device()["agent_version"] == "1.2.0")
                (install / "stop").touch()
                supervisor.wait(timeout=25)
                supervisor = None
                wait_for(lambda: not c.get("/api/v1/devices").json()[0]["online"])
                offline_release = publish("1.4.0")
                assert not any(j["release_id"] == offline_release for j in c.get("/api/v1/updates").json())
                supervisor = subprocess.Popen([python, str(install / "supervisor.py"), str(install)],
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                offline_job = wait_job(offline_release)
                wait_for(lambda: status(offline_job, "completed"))
                wait_for(lambda: device() and device()["agent_version"] == "1.4.0")
            print("PASS: button publication, signed online update, rollback, offline catch-up")
        finally:
            if supervisor:
                (install / "stop").touch()
                try:
                    supervisor.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    supervisor.kill()
                    supervisor.wait()
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
