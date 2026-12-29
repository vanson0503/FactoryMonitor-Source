"""Fetch a public certificate and verify its out-of-band SHA-256 fingerprint."""
import argparse
import hashlib
import hmac
import ssl
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

p = argparse.ArgumentParser()
p.add_argument("--server", required=True)
p.add_argument("--fingerprint", required=True)
p.add_argument("--output", type=Path, required=True)
args = p.parse_args()
url = urlsplit(args.server)
if url.scheme != "https" or not url.hostname or url.username or url.password:
    p.error("Server URL must use HTTPS")
expected = args.fingerprint.replace(":", "").strip().lower()
if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
    p.error("Expected a SHA-256 fingerprint")
with urllib.request.urlopen(args.server.rstrip("/") + "/bootstrap/ca.pem",
                            context=ssl._create_unverified_context(), timeout=30) as response:
    data = response.read(65537)
if len(data) > 65536:
    p.error("Certificate too large")
der = ssl.PEM_cert_to_DER_cert(data.decode("ascii"))
if not hmac.compare_digest(hashlib.sha256(der).hexdigest(), expected):
    p.error("Certificate fingerprint mismatch")
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_bytes(data)
