import json
import subprocess
import sys
import time
import zipfile
import pytest
from client.supervisor import release_path
from client.updater import extract_release


def test_zip_traversal_rejected(tmp_path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("client/main.py", "")
        z.writestr("shared/protocol.py", "")
        z.writestr("../escape", "bad")
    with pytest.raises(ValueError):
        extract_release(archive, tmp_path / "out")
    assert not (tmp_path / "escape").exists()
    with pytest.raises(ValueError):
        release_path(tmp_path, "../outside")


def test_empty_agent_files_rejected(tmp_path):
    archive = tmp_path / "empty.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("client/main.py", "")
        z.writestr("client/version.py", 'VERSION = "1.0.0"')
        z.writestr("shared/protocol.py", 'VERSION = "1.0.0"')
    with pytest.raises(ValueError, match="rỗng"):
        extract_release(archive, tmp_path / "out")
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("healthy", [True, False])
def test_supervisor_switch_and_rollback(tmp_path, healthy):
    root = tmp_path / "install"
    old = root / "releases/old/client"
    new = root / "releases/new/client"
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    (old / "__init__.py").touch()
    (new / "__init__.py").touch()
    (root / "active.json").write_text(json.dumps({"release": "releases/old"}))
    (old / "main.py").write_text(
        "import os,sys,time,json\nfrom pathlib import Path\n"
        "r=Path(os.environ['FM_INSTALL_DIR'])\n"
        "if not (r/'result.json').exists():\n"
        " (r/'pending.json').write_text(json.dumps({'job':'test','release':'releases/new'}))\n"
        " sys.exit(75)\n"
        "time.sleep(30)\n", encoding="utf-8")
    code = ("import os,time\nfrom pathlib import Path\n"
            "if 'FM_HEALTH_FILE' in os.environ: Path(os.environ['FM_HEALTH_FILE']).touch()\n"
            "time.sleep(30)\n") if healthy else "raise SystemExit(1)\n"
    (new / "main.py").write_text(code, encoding="utf-8")
    supervisor = __import__("pathlib").Path(__file__).resolve().parents[1] / "client/supervisor.py"
    proc = subprocess.Popen([sys.executable, str(supervisor), str(root)])
    try:
        deadline = time.monotonic() + 15
        while not (root / "result.json").exists() and proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)
        result = json.loads((root / "result.json").read_text())
        assert result["status"] == ("completed" if healthy else "rolled_back")
        active = json.loads((root / "active.json").read_text())["release"]
        assert active == ("releases/new" if healthy else "releases/old")
    finally:
        (root / "stop").touch()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
