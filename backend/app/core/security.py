"""Password hashing, TOTP, session tokens and at-rest encryption for the single dashboard user."""

from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import timedelta
from typing import Any

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from cryptography.fernet import Fernet, InvalidToken

from app.core.clock import get_clock

_hasher = PasswordHasher()
_JWT_ALG = "HS256"
MIN_PASSWORD_LENGTH = 12


class InvalidSession(Exception):
    pass


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerificationError:
        return False


def new_totp_secret() -> str:
    return pyotp.random_base32()


def totp_provisioning_uri(secret: str, username: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name="NEXUS AI")


def verify_totp(secret: str, code: str) -> bool:
    code = code.strip().replace(" ", "")
    if not code.isdigit():
        return False
    return pyotp.TOTP(secret).verify(code, for_time=get_clock().now(), valid_window=1)


def _derive_key(secret_key: str, purpose: str) -> bytes:
    digest = hashlib.sha256(f"{purpose}:{secret_key}".encode()).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt(secret_key: str, plaintext: str, purpose: str = "at-rest") -> str:
    return Fernet(_derive_key(secret_key, purpose)).encrypt(plaintext.encode()).decode()


def decrypt(secret_key: str, token: str, purpose: str = "at-rest") -> str:
    try:
        return Fernet(_derive_key(secret_key, purpose)).decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("cannot decrypt: wrong key or corrupted value") from exc


def issue_session_token(secret_key: str, user_id: int, ttl: timedelta) -> str:
    now = get_clock().now()
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
        "jti": uuid.uuid4().hex,
        "typ": "session",
    }
    return jwt.encode(claims, _derive_key(secret_key, "session").decode(), algorithm=_JWT_ALG)


def decode_session_token(secret_key: str, token: str) -> int:
    try:
        claims = jwt.decode(
            token,
            _derive_key(secret_key, "session").decode(),
            algorithms=[_JWT_ALG],
            # Expiry is checked below against NEXUS's clock (get_clock), not PyJWT's wall clock, so simulated clocks
            # (tests, replays) behave consistently.
            options={"require": ["exp", "sub", "typ"], "verify_iat": False, "verify_exp": False},
            leeway=0,
        )
    except jwt.PyJWTError as exc:
        raise InvalidSession(str(exc)) from exc
    if claims.get("typ") != "session":
        raise InvalidSession("wrong token type")
    if claims["exp"] <= get_clock().now().timestamp():
        raise InvalidSession("expired")
    return int(claims["sub"])
