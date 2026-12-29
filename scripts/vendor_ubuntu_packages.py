"""Refresh the bundled Ubuntu repositories on a development machine with Internet access.

Requires gpgv and a keyring containing the Ubuntu 2018 archive key. Installation
uses the resulting local repositories and never runs this script.
"""
import argparse
import concurrent.futures
import hashlib
import lzma
import os
import re
import subprocess
import urllib.request
from functools import cmp_to_key
from pathlib import Path

FINGERPRINT = "F6ECB3762474EDA9D21B7022871920D1991BC93C"
TARGETS = {
    "jammy": ("22.04", ["postgresql", "openssl", "ca-certificates"]),
    "resolute": ("26.04", ["libx11-6", "libxtst6", "libxrandr2", "libxext6", "libxrender1",
                           "libxft2", "libfontconfig1", "ca-certificates", "gstreamer1.0-tools",
                           "gstreamer1.0-pipewire", "gstreamer1.0-plugins-base"]),
}


def part_compare(a, b):
    def order(c):
        return -1 if c == "~" else 0 if not c else ord(c) if c.isalpha() else ord(c) + 256
    while a or b:
        while (a and not a[0].isdigit()) or (b and not b[0].isdigit()):
            x = a[0] if a and not a[0].isdigit() else ""
            y = b[0] if b and not b[0].isdigit() else ""
            if order(x) != order(y):
                return (order(x) > order(y)) - (order(x) < order(y))
            a, b = a[len(x):], b[len(y):]
        x = re.match(r"\d*", a)[0]; y = re.match(r"\d*", b)[0]
        if int(x or 0) != int(y or 0):
            return (int(x or 0) > int(y or 0)) - (int(x or 0) < int(y or 0))
        a, b = a[len(x):], b[len(y):]
    return 0


def version_compare(a, b):
    def split(v):
        epoch, rest = v.split(":", 1) if ":" in v else ("0", v)
        upstream, revision = rest.rsplit("-", 1) if "-" in rest else (rest, "0")
        return int(epoch), upstream, revision
    a, b = split(a), split(b)
    return ((a[0] > b[0]) - (a[0] < b[0])) or part_compare(a[1], b[1]) or part_compare(a[2], b[2])


def fields(stanza):
    return dict(line.split(": ", 1) for line in stanza.splitlines()
                if line and not line[0].isspace() and ": " in line)


def download(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "FactoryMonitor-vendor"}), timeout=120) as response:
        return response.read()


def msys_path(path):
    path = str(path.resolve())
    return "/" + path.replace("\\", "/").replace(":", "") if os.name == "nt" else path


def load_index(suite, mirror, keyring, gpgv):
    base = f"https://{mirror}.ubuntu.com/ubuntu"
    signed = download(f"{base}/dists/{suite}/InRelease")
    import tempfile
    with tempfile.TemporaryDirectory() as temp:
        release = Path(temp) / "InRelease"
        release.write_bytes(signed)
        result = subprocess.run([gpgv, "--status-fd", "1", "--keyring", msys_path(keyring), msys_path(release)],
                                capture_output=True, text=True, check=True)
        if f"VALIDSIG {FINGERPRINT} " not in result.stdout:
            raise ValueError(f"Unexpected Ubuntu signing key for {suite}")
    match = re.search(rb"^ ([0-9a-f]{64})\s+\d+\s+main/binary-amd64/Packages\.xz$", signed, re.M)
    if not match:
        raise ValueError(f"Missing signed index hash: {suite}")
    index = download(f"{base}/dists/{suite}/main/binary-amd64/Packages.xz")
    if hashlib.sha256(index).hexdigest() != match[1].decode():
        raise ValueError(f"Index changed or checksum failed: {suite}; retry")
    return base, lzma.decompress(index).decode("utf-8"), match[1].decode()


def dependency(group, packages, providers):
    for item in group.split("|"):
        match = re.match(r"\s*([a-z0-9][a-z0-9+.-]*)(?::[a-z0-9-]+)?(?:\s*\((<<|<=|=|>=|>>)\s*([^)]*)\))?", item)
        if not match:
            continue
        name, op, version = match.groups()
        candidates = [name] if name in packages else providers.get(name, [])
        for candidate in candidates:
            cmp = version_compare(packages[candidate][0]["Version"], version) if op else 0
            if not op or {"<<": cmp < 0, "<=": cmp <= 0, "=": cmp == 0, ">=": cmp >= 0, ">>": cmp > 0}[op]:
                return candidate
    raise ValueError(f"Unresolved dependency {group!r}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keyring", type=Path, required=True)
    parser.add_argument("--gpgv", default="gpgv")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "apt")
    parser.add_argument("--distro", choices=TARGETS, help="Refresh only this Ubuntu release")
    args = parser.parse_args()
    for distro, (version, roots) in TARGETS.items():
        if args.distro and args.distro != distro:
            continue
        packages, indexes = {}, []
        for suffix, mirror in (("", "archive"), ("-updates", "archive"), ("-security", "security")):
            base, index, digest = load_index(distro + suffix, mirror, args.keyring, args.gpgv)
            indexes.append(f"{distro + suffix} {digest}")
            for stanza in index.strip().split("\n\n"):
                data = fields(stanza)
                name = data.get("Package")
                if not name or data.get("Architecture") not in ("amd64", "all"):
                    continue
                if name not in packages or version_compare(data["Version"], packages[name][0]["Version"]) > 0:
                    packages[name] = data, stanza, base
        providers = {}
        for name, (data, _, _) in packages.items():
            for provided in data.get("Provides", "").split(","):
                if provided.strip():
                    providers.setdefault(provided.strip().split()[0], []).append(name)
        selected, pending = set(), list(roots)
        while pending:
            name = pending.pop()
            if name in selected:
                continue
            if name not in packages:
                raise ValueError(f"Missing package {name}")
            selected.add(name)
            data = packages[name][0]
            for group in (data.get("Pre-Depends", "") + "," + data.get("Depends", "")).split(","):
                if group.strip():
                    pending.append(dependency(group, packages, providers))
        target = args.output / f"ubuntu-{version}-amd64"
        pool = target / "pool"
        pool.mkdir(parents=True, exist_ok=True)

        def fetch(name):
            data, _, base = packages[name]
            path = pool / Path(data["Filename"]).name
            digest = data["SHA256"]
            if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                content = download(base + "/" + data["Filename"])
                if hashlib.sha256(content).hexdigest() != digest:
                    raise ValueError(f"Package checksum failed: {name}")
                path.write_bytes(content)
            return name, path, digest

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            results = list(executor.map(fetch, sorted(selected)))
        stanzas, sums = [], []
        for name, path, digest in results:
            stanza = packages[name][1]
            stanza = re.sub(r"^Filename: .*$", "Filename: pool/" + path.name, stanza, flags=re.M)
            stanzas.append(stanza)
            sums.append(f"{digest}  pool/{path.name}")
        index = ("\n\n".join(stanzas) + "\n\n").encode()
        (target / "Packages").write_bytes(index)
        sums.insert(0, hashlib.sha256(index).hexdigest() + "  Packages")
        (target / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8", newline="\n")
        (target / "SOURCES.txt").write_text("Ubuntu archive signing key: " + FINGERPRINT + "\n" +
                                           "\n".join(indexes) + "\n", encoding="utf-8", newline="\n")
        print(target, len(results), "packages")


if __name__ == "__main__":
    main()
