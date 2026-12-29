import base64
import hashlib
import hmac
import secrets
from shared.paths import valid_relative
from fastapi import HTTPException


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
    return base64.b64encode(salt + key).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        raw = base64.b64decode(stored, validate=True)
        key = hashlib.scrypt(password.encode(), salt=raw[:16], n=16384, r=8, p=1)
        return hmac.compare_digest(raw[16:], key)
    except (ValueError, TypeError):
        return False


def safe_relative(path: str) -> str:
    # Reject Windows separators, drive letters, absolute paths and traversal on every OS.
    if not valid_relative(path):
        raise HTTPException(400, "Đường dẫn không hợp lệ")
    return path


def resolve_under(root, relative: str):
    from pathlib import Path
    safe_relative(relative)
    root = Path(root).resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root):
        raise HTTPException(403, "Đường dẫn nằm ngoài thư mục được phép")
    return target
