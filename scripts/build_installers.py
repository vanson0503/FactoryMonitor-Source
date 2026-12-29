"""Optionally build self-extracting Linux installers on a development machine."""
import argparse
import base64
import hashlib
import io
import tarfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--output", type=Path, default=root / "dist/installers")
parser.add_argument("--kind", choices=("all", "linux", "server"), default="all")
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
config = args.output / "factorymonitor.conf"
if not config.exists():
    config.write_text("SERVER_HOST=\nPORT=8888\nCA_SHA256=\nENROLLMENT_TOKEN=\n", encoding="utf-8")


def bundle(target):
    wheel_dir = root / "wheels" / target / "py312-linux-x86_64"
    runtimes = list((root / "runtimes").glob("cpython-3.12.16+*-linux-gnu-install_only_stripped.tar.gz"))
    if len(runtimes) != 1 or not list(wheel_dir.glob("*.whl")):
        raise SystemExit("Missing bundled Python or Python 3.12 Linux wheels")
    apt_dir = root / "apt" / ("ubuntu-22.04-amd64" if target == "server" else "ubuntu-26.04-amd64")
    if not (apt_dir / "SHA256SUMS").is_file():
        raise SystemExit("Missing bundled Ubuntu repository")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz", compresslevel=1) as archive:
        for folder in ("server", "client", "shared", "migrations", "requirements", "scripts", "deploy", "installers"):
            for path in sorted((root / folder).rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts and path.suffix in (".py", ".txt", ".html", ".css", ".js", ".ini", ".mako", ".service", ".sh"):
                    archive.add(path, path.relative_to(root).as_posix(), recursive=False)
        for path in [root / "alembic.ini", root / "pyproject.toml", runtimes[0], *sorted(wheel_dir.glob("*.whl"))]:
            archive.add(path, path.relative_to(root).as_posix(), recursive=False)
        archive.add(apt_dir, apt_dir.relative_to(root).as_posix())
        if target == "server":
            remote_repo = root / "apt/ubuntu-26.04-amd64"
            remote_wheel = root / "wheels/client-remote/py312-linux-x86_64/dbus_next-0.2.3-py3-none-any.whl"
            archive.add(remote_repo, remote_repo.relative_to(root).as_posix())
            archive.add(remote_wheel, remote_wheel.relative_to(root).as_posix())
    return buffer.getvalue()


for kind, target, filename in (("linux", "client-remote", "install-linux-client.sh"),
                               ("server", "server", "install-linux-server.sh")):
    if args.kind not in ("all", kind):
        continue
    data = bundle(target)
    template = (root / "installers/linux_entry.sh").read_text(encoding="utf-8")
    template = template.replace("__KIND__", "client" if kind == "linux" else "server")
    template = template.replace("__PAYLOAD_SHA256__", hashlib.sha256(data).hexdigest())
    payload = base64.b64encode(data).decode("ascii")
    output = template + "\n".join(payload[i:i+100] for i in range(0, len(payload), 100)) + "\n"
    (args.output / filename).write_text(output, encoding="utf-8", newline="\n")
    print(filename, len(output), "bytes")
