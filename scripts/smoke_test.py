"""Run an isolated live HTTP smoke test without modifying existing installations."""
import os
import argparse
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ui", action="store_true", help="Kiểm thử Dashboard bằng Playwright")
    parser.add_argument("--browser", default=os.environ.get("FM_BROWSER_PATH", ""),
                        help="Đường dẫn Chromium/Edge; bỏ trống để dùng Chromium của Playwright")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="factorymonitor-smoke-") as tmp:
        root = Path(tmp)
        os.environ.update(DATABASE_URL=f"sqlite:///{root / 'server.db'}", DATA_DIR=str(root / "server"),
                          ENROLLMENT_TOKEN="smoke-enrollment", COOKIE_SECURE="false",
                          FM_DATA_DIR=str(root / "agent"))
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "server.app:app",
                                   "--host", "127.0.0.1", "--port", str(port)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try:
                    if httpx.get(url + "/health", timeout=1).is_success:
                        break
                except httpx.HTTPError:
                    pass
                if server.poll() is not None:
                    raise RuntimeError("Server dừng sớm")
                time.sleep(0.2)
            else:
                raise RuntimeError("Server không sẵn sàng")
            from client.installer import install
            install("SMOKE-PC", url, "smoke-enrollment", root / "allowed", allow_local=True)
            subprocess.run([sys.executable, "-m", "client.main", "--once"], check=True)
            with httpx.Client(base_url=url) as c:
                headers = {}
                devices = c.get("/api/v1/devices", headers=headers).json()
                assert len(devices) == 1 and devices[0]["online"]
                assert c.get("/").status_code == 200
                device_id = devices[0]["id"]
                sent = c.post("/api/v1/transfers/send", headers=headers,
                    data={"device_id": str(device_id), "path": "sample.txt"},
                    files={"file": ("sample.txt", b"factorymonitor smoke")})
                sent.raise_for_status()
                subprocess.run([sys.executable, "-m", "client.main", "--once"], check=True)
                assert (root / "allowed/sample.txt").read_bytes() == b"factorymonitor smoke"
                received = c.post("/api/v1/transfers/receive", headers=headers,
                                  json={"device_id": device_id, "path": "sample.txt"})
                received.raise_for_status()
                subprocess.run([sys.executable, "-m", "client.main", "--once"], check=True)
                downloaded = c.get("/api/v1/transfers/" + received.json()["id"] + "/download", headers=headers)
                assert downloaded.content == b"factorymonitor smoke"
            if args.ui:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(headless=True, executable_path=args.browser or None)
                    page = browser.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(url)
                    page.locator("#devices").wait_for(state="visible")
                    assert page.locator("#summary .stat-card").count() == 4
                    page.get_by_role("button", name="Chi tiết").click()
                    page.locator("#detail").wait_for(state="visible")
                    page.locator("#detail .close-button").click()
                    for tab in ("files", "updates", "remote", "devices"):
                        page.locator(f'nav [data-tab="{tab}"]').click()
                        page.locator("#" + tab).wait_for(state="visible")
                        if tab == "updates":
                            assert page.locator("#publish").count() == 0
                            assert page.locator("#publishLocal").is_visible()
                        if tab == "files":
                            assert page.locator("#fileDevice").is_visible()
                            assert page.locator("#receiveEntries").is_visible()
                            assert page.locator("#openServerPicker").is_visible()
                            page.locator("#openServerPicker").click()
                            assert page.locator("#serverPicker").is_visible()
                            page.locator("#cancelServerPicker").click()
                            assert page.locator("#destEntries").is_visible()
                        if tab == "remote":
                            assert page.locator("#remote .content-card").count() == 1
                            assert page.locator("#remoteForm select").count() == 1
                            assert page.evaluate("document.documentElement.scrollHeight") <= page.viewport_size["height"]
                    assert not errors, errors
                    browser.close()
                print("PASS: browser dashboard, detail, tabs")
            print("PASS: migration, HTTP, enrollment, heartbeat, dashboard, file two-way")
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    # Allow running as a file from the repository root.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
