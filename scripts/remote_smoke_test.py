"""TLS and WebSocket remote smoke test using synthetic frames and input only."""
import hashlib
import argparse
import io
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4
import httpx
from PIL import Image
from websockets.sync.client import connect


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", default="", help="Optional Edge/Chromium executable")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="fm-remote-") as tmp:
        root = Path(tmp)
        env = dict(os.environ, FM_DB_PASSWORD="a"*48, FM_SETUP_TOKEN="b"*48)
        subprocess.run([sys.executable, "scripts/create_server_config.py", "--host", "127.0.0.1",
                        "--config-dir", str(root / "cert")], env=env, check=True, stdout=subprocess.DEVNULL)
        cert = root / "cert/ca.pem"
        fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        env.update(DATABASE_URL=f"sqlite:///{root / 'test.db'}", DATA_DIR=str(root / "data"),
                   ENROLLMENT_TOKEN="test-enrollment", TLS_CERTIFICATE=str(cert), ALLOWED_HOSTS="127.0.0.1")
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        url = f"https://127.0.0.1:{port}"
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "server.app:app", "--host", "127.0.0.1",
            "--port", str(port), "--ssl-keyfile", str(root / "cert/server.key"), "--ssl-certfile", str(root / "cert/server.crt")],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with httpx.Client(base_url=url, verify=str(cert), timeout=3) as c:
                for _ in range(100):
                    try:
                        if c.get("/health").is_success:
                            break
                    except httpx.HTTPError:
                        pass
                    if proc.poll() is not None:
                        raise RuntimeError("Server exited")
                    time.sleep(0.2)
                else:
                    raise RuntimeError("Server did not start")
                pinned = root / "pinned.pem"
                subprocess.run([sys.executable, "scripts/bootstrap_ca.py", "--server", url,
                                "--fingerprint", fingerprint, "--output", str(pinned)], check=True)
                assert pinned.read_bytes() == cert.read_bytes()
                credential = str(uuid4()) + str(uuid4())
                r = c.post("/api/v1/agents/register", headers={"X-Enrollment-Token": "test-enrollment"},
                           json=dict(device_uuid=str(uuid4()), device_name="REMOTE-TEST", credential=credential))
                r.raise_for_status()
                did = r.json()["id"]
                token = c.post("/api/v1/agents/remote-credential",
                               headers={"Authorization": "Bearer " + credential}).json()["credential"]
                ctx = ssl.create_default_context(cafile=str(pinned))
                if args.browser:
                    from playwright.sync_api import sync_playwright
                    with sync_playwright() as pw:
                        browser = pw.chromium.launch(executable_path=args.browser, headless=True)
                        page = browser.new_page(ignore_https_errors=True)
                        sid = c.post(f"/api/v1/devices/{did}/remote-sessions", json={"mode": "control"}).json()["id"]
                        page.goto(url + "/remote/" + sid)
                        page.wait_for_function("document.querySelector('#state').textContent.includes('chờ')")
                        wsbase = f"wss://127.0.0.1:{port}/ws/remote/{sid}"
                        with connect(wsbase + "/device", ssl=ctx,
                                     additional_headers={"Authorization": "Bearer " + token}) as device:
                            assert '"active"' in device.recv()
                            image = io.BytesIO()
                            Image.new("RGB", (160, 100), "navy").save(image, "JPEG")
                            device.send(image.getvalue())
                            page.wait_for_function("document.querySelector('#screen').width === 160")
                            page.locator("#screen").click()
                            for _ in range(10):
                                if '"down"' in device.recv(timeout=3):
                                    break
                            else:
                                raise AssertionError("Mouse input not relayed")
                            page.locator("#stop").click()
                        browser.close()
                    print("PASS: browser remote canvas and input")
                sid = c.post(f"/api/v1/devices/{did}/remote-sessions", json={"mode": "control"}).json()["id"]
                wsbase = f"wss://127.0.0.1:{port}/ws/remote/{sid}"
                with connect(wsbase + "/browser", ssl=ctx, origin=url) as browser:
                    assert '"requested"' in browser.recv()
                    with connect(wsbase + "/device", ssl=ctx,
                                 additional_headers={"Authorization": "Bearer " + token}) as device:
                        assert '"active"' in device.recv()
                        assert '"active"' in browser.recv()
                        image = io.BytesIO()
                        Image.new("RGB", (160, 100), "navy").save(image, "JPEG")
                        device.send(image.getvalue())
                        assert browser.recv() == image.getvalue()
                        browser.send('{"type":"keydown","key":"a"}')
                        assert '"keydown"' in device.recv()
                        c.post(f"/api/v1/remote-sessions/{sid}/end").raise_for_status()
                assert c.get("/api/v1/remote-sessions").json()[0]["status"] == "ended"
            print("PASS: pinned TLS, WSS frame relay, input relay, session termination")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    main()
