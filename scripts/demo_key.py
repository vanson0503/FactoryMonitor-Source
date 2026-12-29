"""Create one persistent signing key for the local demo server."""
from pathlib import Path
import sys
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

folder = Path(sys.argv[1])
folder.mkdir(parents=True, exist_ok=True)
private = folder / "release.key"
public = folder / "release-public.pem"
if private.exists() != public.exists():
    raise SystemExit("Demo signing key pair is incomplete")
if not private.exists():
    key = Ed25519PrivateKey.generate()
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    public.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                     serialization.PublicFormat.SubjectPublicKeyInfo))
