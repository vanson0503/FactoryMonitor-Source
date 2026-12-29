"""Validate optional self-extracting Linux installers without installing services."""
import argparse
import base64
import hashlib
import io
import tarfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--folder", type=Path, default=root / "dist/installers")
args = parser.parse_args()
assert (args.folder / "factorymonitor.conf").is_file(), "Missing shared installer config"
for name in ("install-linux-client.sh", "install-linux-server.sh"):
    text = (args.folder / name).read_text(encoding="utf-8")
    header, payload = text.split("\n__PAYLOAD__\n", 1)
    data = base64.b64decode("".join(payload.splitlines()), validate=True)
    digest = hashlib.sha256(data).hexdigest()
    assert digest in header, "Payload SHA256 mismatch"
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        names = set(archive.getnames())
        for required in ("server/app.py", "client/remote_desktop.py", "client/version.py", "shared/hashing.py",
                         "installers/bundled_python.sh", "installers/bundled_ubuntu.sh",
                         "installers/install_source_linux.sh", "scripts/bootstrap_ca.py",
                         "scripts/prepare_client_runtime.py", "shared/client_runtime.py"):
            assert required in names, (name, required)
        target = "server" if "server" in name else "client-remote"
        assert any(p.startswith(f"wheels/{target}/py312-linux-x86_64/") for p in names)
        runtime = next(p for p in names if p.startswith("runtimes/cpython-3.12.16+") and p.endswith(".tar.gz"))
        assert hashlib.sha256(archive.extractfile(runtime).read()).hexdigest() == "cd332a11067f6b347839bc5f88a350b0bc00437a1e1db7629d66e03a7d4fba56"
        apt_dir = "apt/ubuntu-22.04-amd64" if "server" in name else "apt/ubuntu-26.04-amd64"
        sums = archive.extractfile(apt_dir + "/SHA256SUMS").read().decode()
        expected = ("16e6d6c431666626c775d4f22a0834adb7bbc20bd4127a48104936d91f4cad3e" if "server" in name
                    else "9d74b2a5ccc4f0a2046d334d83e125fb42a7e2d4d9dcc21722bb4e1b215e767c")
        assert hashlib.sha256(sums.encode()).hexdigest() == expected
        for line in sums.splitlines():
            digest, path = line.split("  ", 1)
            assert hashlib.sha256(archive.extractfile(apt_dir + "/" + path).read()).hexdigest() == digest, path
        if "server" in name:
            remote_sums = archive.extractfile("apt/ubuntu-26.04-amd64/SHA256SUMS").read()
            assert hashlib.sha256(remote_sums).hexdigest() == "9d74b2a5ccc4f0a2046d334d83e125fb42a7e2d4d9dcc21722bb4e1b215e767c"
            wheel = "wheels/client-remote/py312-linux-x86_64/dbus_next-0.2.3-py3-none-any.whl"
            assert hashlib.sha256(archive.extractfile(wheel).read()).hexdigest() == "58948f9aff9db08316734c0be2a120f6dc502124d9642f55e90ac82ffb16a18b"
    print(name, "SHA256", digest)
