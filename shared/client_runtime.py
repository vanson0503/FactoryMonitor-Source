"""Pinned Ubuntu repository and wheel for the GNOME Remote runtime."""
import hashlib
import re
from pathlib import Path

REPO = "apt/ubuntu-26.04-amd64"
REPO_SUM = "9d74b2a5ccc4f0a2046d334d83e125fb42a7e2d4d9dcc21722bb4e1b215e767c"
WHEEL = "wheels/client-remote/py312-linux-x86_64/dbus_next-0.2.3-py3-none-any.whl"
WHEEL_SUM = "58948f9aff9db08316734c0be2a120f6dc502124d9642f55e90ac82ffb16a18b"
PLATFORM = "linux-x86_64-py312"
ENDPOINT = "/api/v1/agents/runtime/ubuntu-26.04-amd64"
MAX_ARCHIVE = 128 * 1024 * 1024


def file_sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_sums(content):
    if len(content) > 128 * 1024 or hashlib.sha256(content).hexdigest() != REPO_SUM:
        raise ValueError("Sai SHA256 manifest kho Ubuntu")
    result = {}
    for line in content.decode("ascii").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (Packages|pool/[A-Za-z0-9+_.%:~-]+\.deb)", line)
        if not match or match[2] in result:
            raise ValueError("Manifest kho Ubuntu không hợp lệ")
        result[match[2]] = match[1]
    if "Packages" not in result:
        raise ValueError("Thiếu Packages")
    return result


def repository_files(root):
    root = Path(root).resolve()
    sums_name = REPO + "/SHA256SUMS"
    sums = root / sums_name
    if sums.is_symlink() or not sums.resolve().is_relative_to(root):
        raise ValueError("Đường dẫn manifest không hợp lệ")
    entries = parse_sums(sums.read_bytes())
    expected = {sums_name: REPO_SUM, WHEEL: WHEEL_SUM}
    expected.update({REPO + "/" + name: digest for name, digest in entries.items()})
    for name, digest in expected.items():
        path = root / name
        if path.is_symlink() or not path.resolve().is_relative_to(root) or file_sha(path) != digest:
            raise ValueError("Sai SHA256 gói Remote: " + name)
    return expected
