"""Kite login session lifecycle.

Flow: authenticated user asks for a login URL → we mint a one-time ``state`` (Redis, 10 min) and pass it through
Kite's ``redirect_params`` → Kite redirects to ``/api/kite/callback?request_token=…&state=…`` → we consume the state
(single use), exchange the token server-side, and store the access token **encrypted**. The token never reaches the
browser, logs or any LLM. Access tokens expire at 06:00 IST the next day (Kite docs), so ``expires_at`` is set to that.
"""

from __future__ import annotations

import secrets
from datetime import datetime, time, timedelta
from urllib.parse import quote, urlencode

from redis import Redis
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.brokers.kite.gateway import KiteGateway
from app.core.clock import IST, get_clock
from app.core.config import Settings
from app.core.security import decrypt, encrypt
from app.db.models import KiteSession

LOGIN_ENDPOINT = "https://kite.zerodha.com/connect/login"
_STATE_PREFIX = "nexus:kite:state:"
_STATE_TTL = 600
TOKEN_PURPOSE = "kite"  # noqa: S105  (encryption context label, not a secret)


def next_expiry(login_at: datetime) -> datetime:
    """06:00 IST following the login. A login before 06:00 IST expires at 06:00 the same day."""
    local = login_at.astimezone(IST)
    six = datetime.combine(local.date(), time(6, 0), IST)
    return six if local < six else six + timedelta(days=1)


def create_login_state(r: Redis) -> str:
    state = secrets.token_urlsafe(24)
    r.set(_STATE_PREFIX + state, "1", ex=_STATE_TTL)
    return state


def consume_login_state(r: Redis, state: str) -> bool:
    if not state or len(state) > 128:
        return False
    return r.getdel(_STATE_PREFIX + state) is not None


def login_url(api_key: str, state: str) -> str:
    return f"{LOGIN_ENDPOINT}?v=3&api_key={quote(api_key)}&redirect_params={quote(urlencode({'state': state}))}"


def active_session(db: Session, now: datetime | None = None) -> KiteSession | None:
    now = now or get_clock().now()
    return db.scalar(
        select(KiteSession)
        .where(KiteSession.invalidated_at.is_(None), KiteSession.expires_at > now)
        .order_by(KiteSession.id.desc())
        .limit(1)
    )


def store_session(
    db: Session, secret_key: str, kite_user_id: str, access_token: str, login_time: datetime | None, mode: str
) -> KiteSession:
    now = get_clock().now()
    db.execute(
        update(KiteSession)
        .where(KiteSession.invalidated_at.is_(None))
        .values(invalidated_at=now, invalidated_reason="superseded by new login")
    )
    s = KiteSession(
        kite_user_id=kite_user_id,
        access_token_enc=encrypt(secret_key, access_token, TOKEN_PURPOSE),
        login_time=login_time,
        expires_at=next_expiry(now),
    )
    db.add(s)
    db.flush()
    audit.append(db, actor="kite", action="kite_login", entity="kite_session", entity_id=str(s.id), mode=mode,
                 after={"kite_user_id": kite_user_id, "expires_at": s.expires_at.isoformat()})
    return s


def invalidate_active(db: Session, reason: str, mode: str) -> None:
    s = active_session(db)
    if s is None:
        return
    s.invalidated_at = get_clock().now()
    s.invalidated_reason = reason
    audit.append(db, actor="system", action="kite_session_invalidated", entity="kite_session", entity_id=str(s.id),
                 mode=mode, after={"reason": reason})


def gateway_for(db: Session, settings: Settings) -> KiteGateway | None:
    """A gateway authenticated with today's token, or ``None`` if Kite isn't configured or not logged in."""
    if not settings.kite_configured:
        return None
    s = active_session(db)
    if s is None:
        return None
    token = decrypt(settings.secret_key.get_secret_value(), s.access_token_enc, TOKEN_PURPOSE)
    return KiteGateway(settings.kite_api_key, token)
