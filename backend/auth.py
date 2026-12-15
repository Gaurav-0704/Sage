"""Password hashing + JWT token helpers.

We use the `bcrypt` library directly (no `passlib`) so we don't get caught
by passlib's self-tests on bcrypt >= 4.1. bcrypt has a hard 72-byte limit
on the password, which we enforce by truncation.
"""

import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
from jose import jwt, JWTError

log = logging.getLogger("sage.auth")

# Values that have shipped in examples/defaults. Never accept them as a real key.
_PLACEHOLDER_KEYS = {
    "",
    "change-me-in-production",
    "change-me",
    "sage-erp-dev-secret-change-in-production",
}
MIN_SECRET_LEN = 32


def is_production() -> bool:
    """True when running as a real deployment.

    Explicit: SAGE_ENV=production. Implicit: any Railway-provided env var, so a
    Railway deploy can never silently fall back to a weak key.
    """
    if os.getenv("SAGE_ENV", "").strip().lower() == "production":
        return True
    return any(os.getenv(v) for v in ("RAILWAY_ENVIRONMENT", "RAILWAY_ENVIRONMENT_NAME",
                                      "RAILWAY_PROJECT_ID"))


def load_secret_key() -> str:
    """Return the JWT signing key, failing fast in production if it is unsafe.

    - Production: SECRET_KEY must be set, not a known placeholder, and at least
      32 characters. Otherwise startup aborts with a RuntimeError.
    - Development: a missing/placeholder key is replaced by a random per-process
      key (sessions end on restart). There is no hardcoded fallback anywhere.
    """
    key = (os.getenv("SECRET_KEY") or "").strip()
    unsafe = key in _PLACEHOLDER_KEYS or len(key) < MIN_SECRET_LEN
    if not unsafe:
        return key
    if is_production():
        raise RuntimeError(
            "SECRET_KEY is missing, a placeholder, or shorter than "
            f"{MIN_SECRET_LEN} characters. Set a strong value, e.g. "
            "`python -c \"import secrets; print(secrets.token_urlsafe(48))\"`.")
    if key and key not in _PLACEHOLDER_KEYS:
        log.warning("SECRET_KEY is shorter than %d chars; fine for dev, not for prod.",
                    MIN_SECRET_LEN)
        return key
    log.warning("SECRET_KEY not set; using a random per-process key (dev only).")
    return secrets.token_urlsafe(48)


SECRET_KEY = load_secret_key()
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 12


def _truncate(password: str) -> bytes:
    """bcrypt only accepts up to 72 bytes."""
    return password.encode("utf-8")[:72]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_truncate(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(_truncate(password), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        return None
