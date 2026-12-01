from datetime import UTC, datetime, timedelta

import pyotp
import pytest

from app.core.clock import SimulatedClock, set_clock
from app.core.security import (
    InvalidSession,
    decode_session_token,
    decrypt,
    encrypt,
    hash_password,
    issue_session_token,
    new_totp_secret,
    verify_password,
    verify_totp,
)

KEY = "k" * 40


def test_password_roundtrip_and_min_length() -> None:
    h = hash_password("correct horse battery")
    assert verify_password(h, "correct horse battery")
    assert not verify_password(h, "wrong password!!")
    with pytest.raises(ValueError):
        hash_password("short")


def test_totp_accepts_current_and_rejects_stale_or_garbage() -> None:
    secret = new_totp_secret()
    now = datetime(2026, 11, 26, 4, 0, tzinfo=UTC)
    set_clock(SimulatedClock(now))
    assert verify_totp(secret, pyotp.TOTP(secret).at(now))
    assert not verify_totp(secret, "abcdef")
    assert not verify_totp(secret, pyotp.TOTP(secret).at(now - timedelta(minutes=5)))


def test_encryption_is_purpose_and_key_bound() -> None:
    tok = encrypt(KEY, "secret-value", "totp")
    assert decrypt(KEY, tok, "totp") == "secret-value"
    with pytest.raises(ValueError):
        decrypt(KEY, tok, "kite")
    with pytest.raises(ValueError):
        decrypt("x" * 40, tok, "totp")


def test_session_token_expiry_and_wrong_key() -> None:
    clock = SimulatedClock(datetime(2026, 11, 26, tzinfo=UTC))
    set_clock(clock)
    tok = issue_session_token(KEY, 7, timedelta(minutes=10))
    assert decode_session_token(KEY, tok) == 7
    with pytest.raises(InvalidSession):
        decode_session_token("y" * 40, tok)
    clock.advance(timedelta(minutes=11))
    with pytest.raises(InvalidSession):
        decode_session_token(KEY, tok)
