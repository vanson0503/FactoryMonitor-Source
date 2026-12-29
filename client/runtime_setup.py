"""Install pinned Remote dependencies after a signed Agent update."""
import importlib.util
import importlib.metadata
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from shared.client_runtime import ENDPOINT, MAX_ARCHIVE, REPO, REPO_SUM, WHEEL, WHEEL_SUM, file_sha, parse_sums

PACKAGES = ("gstreamer1.0-tools", "gstreamer1.0-pipewire", "gstreamer1.0-plugins-base")
AUTOSTART = """[Desktop Entry]
Type=Application
Name=FactoryMonitor Remote
Exec=/opt/factorymonitor/venv/bin/python /opt/factorymonitor/remote_launcher.py /etc/factorymonitor/remote.json
Terminal=false
X-GNOME-Autostart-enabled=true
"""


def unpack_runtime(archive, destination):
    """Extract only pinned files into a new, private directory."""
    destination = Path(destination)
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        names = [item.filename for item in infos]
        if (len(infos) > 512 or len(names) != len(set(names))
                or sum(item.file_size for item in infos) > MAX_ARCHIVE
                or any(item.compress_type != zipfile.ZIP_STORED or item.flag_bits & 1 for item in infos)):
            raise ValueError("Gói Remote quá lớn hoặc có tên trùng")
        sums_name = REPO + "/SHA256SUMS"
        if sums_name not in names or z.getinfo(sums_name).file_size > 128 * 1024:
            raise ValueError("Thiếu manifest kho Ubuntu")
        entries = parse_sums(z.read(sums_name))
        expected = {sums_name: REPO_SUM, WHEEL: WHEEL_SUM}
        expected.update({REPO + "/" + name: digest for name, digest in entries.items()})
        if set(names) != set(expected):
            raise ValueError("Gói Remote chứa file không hợp lệ")
        for name, digest in expected.items():
            info = z.getinfo(name)
            if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("Gói Remote chứa liên kết không hợp lệ")
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as inp, target.open("wb") as out:
                shutil.copyfileobj(inp, out, 1024 * 1024)
            if file_sha(target) != digest:
                raise ValueError("Sai SHA256 gói Remote: " + name)
            target.chmod(0o644)
    return destination / REPO, destination / WHEEL


def download_runtime(client, archive):
    with client.stream("GET", ENDPOINT) as response:
        response.raise_for_status()
        size = 0
        with Path(archive).open("wb") as out:
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > MAX_ARCHIVE:
                    raise ValueError("Gói Remote quá lớn")
                out.write(chunk)


def installed_packages():
    result = subprocess.run(["dpkg-query", "-W", "-f=${Status}\\n", *PACKAGES],
                            capture_output=True, text=True, check=False)
    return result.returncode == 0 and result.stdout.splitlines() == ["install ok installed"] * len(PACKAGES)


def install_apt(repo, work, reinstall=False):
    # APT's sandbox user must be able to read the verified local repository.
    for directory, _, _ in os.walk(work):
        Path(directory).chmod(0o755)
    lists = work / "lists"
    cache = work / "cache/archives"
    (lists / "partial").mkdir(parents=True)
    (cache / "partial").mkdir(parents=True)
    sources = work / "sources.list"
    sources.write_text(f"deb [trusted=yes] file:{repo} ./\n", encoding="utf-8")
    options = ["-o", f"Dir::Etc::sourcelist={sources}", "-o", "Dir::Etc::sourceparts=-",
               "-o", f"Dir::State::lists={lists}", "-o", f"Dir::Cache::archives={cache}",
               "-o", f"Dir::Cache::pkgcache={work / 'pkgcache.bin'}",
               "-o", f"Dir::Cache::srcpkgcache={work / 'srcpkgcache.bin'}",
               "-o", "Acquire::Languages=none", "-o", "APT::Get::List-Cleanup=false",
               "-o", "DPkg::Lock::Timeout=120"]
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    subprocess.run(["apt-get", *options, "update"], check=True, env=env)
    command = ["apt-get", *options, "-y", "--no-install-recommends", "--no-remove"]
    if reinstall:
        command.append("--reinstall")
    subprocess.run([*command, "install", *PACKAGES], check=True, env=env)


def gstreamer_ready():
    if not shutil.which("gst-inspect-1.0"):
        return False
    return all(subprocess.run(["gst-inspect-1.0", element], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, check=False).returncode == 0
               for element in ("pipewiresrc", "videoconvert", "videoscale"))


def atomic_install(source, target, mode=0o644):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = Path(source).read_bytes()
    if target.is_file() and target.read_bytes() == data:
        return
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix=".factorymonitor-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temp, mode)
        os.replace(temp, target)
    finally:
        Path(temp).unlink(missing_ok=True)


def start_wayland_helpers():
    result = subprocess.run(["loginctl", "list-sessions", "--no-legend"], capture_output=True, text=True, check=True)
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        sid, uid = parts[:2]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", sid) or not uid.isdecimal():
            continue
        def property_value(prop):
            return subprocess.run(["loginctl", "show-session", sid, "-p", prop, "--value"],
                                  capture_output=True, text=True, check=True).stdout.strip()
        if property_value("Active") != "yes" or property_value("Type") != "wayland":
            continue
        bus = Path(f"/run/user/{uid}/bus")
        if not bus.exists():
            continue
        unit = f"factorymonitor-remote-{uid}"
        active = subprocess.run(["systemctl", "is-active", "--quiet", unit], check=False)
        if active.returncode == 0:
            continue
        subprocess.run(["systemctl", "reset-failed", unit], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False)
        subprocess.run(["systemd-run", "--collect", f"--unit={unit}", f"--uid={uid}",
                        f"--property=BindsTo=session-{sid}.scope", f"--property=After=session-{sid}.scope",
                        f"--setenv=XDG_RUNTIME_DIR=/run/user/{uid}",
                        f"--setenv=DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus",
                        "--setenv=XDG_SESSION_TYPE=wayland", "/opt/factorymonitor/venv/bin/python",
                        "/opt/factorymonitor/remote_launcher.py", "/etc/factorymonitor/remote.json"], check=True)


def ensure_runtime(client, install_dir):
    if not install_dir:
        return
    if sys.platform != "linux" or platform.machine().lower() != "x86_64":
        return
    release = platform.freedesktop_os_release()
    if release.get("ID") != "ubuntu" or release.get("VERSION_ID") != "26.04":
        return
    if os.geteuid() != 0:
        raise PermissionError("Cần quyền root để cài phụ thuộc Remote")
    root = Path(install_dir).resolve()
    if root != Path("/opt/factorymonitor") or not (root / "active.json").is_file():
        raise ValueError("Thư mục cài đặt Agent không hợp lệ")
    packages_installed = installed_packages()
    need_apt = not packages_installed or not gstreamer_ready()
    try:
        need_wheel = (importlib.util.find_spec("dbus_next") is None
                      or importlib.metadata.version("dbus-next") != "0.2.3")
    except importlib.metadata.PackageNotFoundError:
        need_wheel = True
    if need_apt or need_wheel:
        with tempfile.TemporaryDirectory(prefix="factorymonitor-runtime-", dir="/var/tmp") as tmp:
            work = Path(tmp)
            archive = work / "runtime.zip"
            download_runtime(client, archive)
            repo, wheel = unpack_runtime(archive, work / "verified")
            if need_apt:
                install_apt(repo, work, reinstall=packages_installed)
            if need_wheel:
                subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps", str(wheel)], check=True)
    if not gstreamer_ready():
        raise RuntimeError("GStreamer Remote chưa hoạt động")
    atomic_install(Path(__file__).with_name("remote_launcher.py"), root / "remote_launcher.py")
    autostart = Path("/etc/xdg/autostart/factorymonitor-remote.desktop")
    if not autostart.is_file() or autostart.read_text(encoding="utf-8") != AUTOSTART:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False) as f:
            temp = Path(f.name)
            f.write(AUTOSTART)
        try:
            atomic_install(temp, autostart)
        finally:
            temp.unlink(missing_ok=True)
    start_wayland_helpers()
