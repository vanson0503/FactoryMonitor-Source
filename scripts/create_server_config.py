import argparse
import hashlib
import ipaddress
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

p = argparse.ArgumentParser()
p.add_argument("--host", required=True)
p.add_argument("--config-dir", type=Path, required=True)
args = p.parse_args()
try:
    san = x509.IPAddress(ipaddress.ip_address(args.host))
except ValueError:
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", args.host):
        p.error("Invalid hostname")
    san = x509.DNSName(args.host)
folder = args.config_dir
folder.mkdir(parents=True, exist_ok=True)
now = datetime.now(timezone.utc)
ca_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "FactoryMonitor LAN CA")])
ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
      .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
      .not_valid_after(now + timedelta(days=3650)).add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
      .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), False)
      .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False)
      .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                     data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
                     encipher_only=None, decipher_only=None), True)
      .sign(ca_key, hashes.SHA256()))
key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, args.host)])
cert = (x509.CertificateBuilder().subject_name(name).issuer_name(ca_name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=1825)).add_extension(x509.SubjectAlternativeName([san]), False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=True,
                       data_encipherment=False, key_agreement=False, key_cert_sign=False, crl_sign=False,
                       encipher_only=None, decipher_only=None), True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False).sign(ca_key, hashes.SHA256()))
(folder / "server.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
(folder / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
os.chmod(folder / "server.crt", 0o644)
os.chmod(folder / "ca.pem", 0o644)
(folder / "server.key").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                     serialization.NoEncryption()))
os.chmod(folder / "server.key", 0o640)
release_key = Ed25519PrivateKey.generate()
(folder / "release.key").write_bytes(release_key.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
os.chmod(folder / "release.key", 0o600)
(folder / "release-public.pem").write_bytes(release_key.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
os.chmod(folder / "release-public.pem", 0o644)
password, token = os.environ["FM_DB_PASSWORD"], os.environ["FM_SETUP_TOKEN"]
if not all(re.fullmatch(r"[0-9a-f]{48}", s) for s in (password, token)):
    p.error("Invalid generated secrets")
env = (f"DATABASE_URL=postgresql+psycopg://factorymonitor:{password}@localhost/factorymonitor\n"
       f"ENROLLMENT_TOKEN={token}\nDATA_DIR=/var/lib/factorymonitor-server\n"
       f"TLS_CERTIFICATE={folder / 'ca.pem'}\nRELEASE_PUBLIC_KEY={folder / 'release-public.pem'}\n"
       f"RELEASE_SIGNING_KEY={folder / 'release.key'}\nCLIENT_SOURCE_DIR=/opt/factorymonitor-server\n"
       f"SERVER_FILE_ROOT=/var/lib/factorymonitor-server/files\n"
       f"ALLOWED_HOSTS={args.host},localhost,127.0.0.1\n")
(folder / "server.env").write_text(env, encoding="utf-8")
os.chmod(folder / "server.env", 0o640)
print("CA_SHA256=" + ca.fingerprint(hashes.SHA256()).hex())
