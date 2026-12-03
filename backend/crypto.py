"""Field-level Fernet PII encryption and keyed HMAC blind indexing powered by PRIVACY_KEY."""

import base64
import hashlib
import hmac
import os

from cryptography.fernet import Fernet, InvalidToken

from backend import storage  # noqa: F401 - ensures root .env is loaded


def generate_privacy_key() -> str:
    """Return a fresh URL-safe base64 32-byte Fernet encryption key."""
    return Fernet.generate_key().decode("ascii")


def _raw_secret() -> str:
    secret = os.environ.get("PRIVACY_KEY", "").strip()
    if not secret:
        raise RuntimeError(
            "Set PRIVACY_KEY in .env (generate one via: python backend/manage.py new-key)."
        )
    return secret


def _fernet() -> Fernet:
    raw = _raw_secret()
    try:
        decoded = base64.urlsafe_b64decode(raw.encode("ascii"))
        if len(decoded) == 32:
            return Fernet(raw.encode("ascii"))
    except Exception:
        pass
    digest = hashlib.sha256(raw.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_text(value: str | None) -> str:
    """Encrypt a plaintext string at rest using Fernet AES-128-CBC + HMAC."""
    if not value:
        return ""
    return _fernet().encrypt(str(value).encode("utf-8")).decode("ascii")


def decrypt_text(token: str | None) -> str:
    """Decrypt a stored Fernet token back to plaintext (empty strings pass through)."""
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as err:
        raise RuntimeError(
            "Unable to decrypt stored PII record (verify PRIVACY_KEY in .env)."
        ) from err


def blind_index(email: str) -> str:
    """Return a keyed HMAC-SHA256 digest for exact-match email queries without plaintext."""
    normalized = (email or "").strip().lower()
    key = hashlib.sha256(_raw_secret().encode("utf-8")).digest()
    return hmac.new(key, normalized.encode("utf-8"), hashlib.sha256).hexdigest()
