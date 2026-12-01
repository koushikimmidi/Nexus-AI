"""Single-user login: password + TOTP → httpOnly, SameSite=Strict session cookie."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select

from app.api.deps import SESSION_COOKIE, DbDep, SettingsDep, UserDep
from app.audit import log as audit
from app.core.clock import get_clock
from app.core.mode import current_mode
from app.core.security import decrypt, issue_session_token, verify_password, verify_totp
from app.db.models import User
from app.schemas.system import LoginIn, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, response: Response, db: DbDep, settings: SettingsDep) -> UserOut:
    now = get_clock().now()
    key = settings.secret_key.get_secret_value()
    user = db.scalar(select(User).where(User.username == body.username))
    mode = current_mode(db).value

    if user is not None and user.locked_until is not None and user.locked_until > now:
        raise HTTPException(status.HTTP_423_LOCKED, "too many failed attempts; try again later")

    ok = (
        user is not None
        and verify_password(user.password_hash, body.password)
        and verify_totp(decrypt(key, user.totp_secret_enc, "totp"), body.totp)
    )
    if not ok:
        if user is not None:
            user.failed_attempts += 1
            if user.failed_attempts >= settings.login_max_failures:
                user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
                user.failed_attempts = 0
        audit.append(db, actor=body.username[:64], action="login_failed", entity="user", mode=mode)
        db.commit()  # persist the failure count even though we raise
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")

    assert user is not None
    user.failed_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    audit.append(db, actor=user.username, action="login", entity="user", entity_id=str(user.id), mode=mode)

    ttl = timedelta(minutes=settings.session_ttl_minutes)
    response.set_cookie(
        SESSION_COOKIE,
        issue_session_token(key, user.id, ttl),
        max_age=int(ttl.total_seconds()),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/api",
    )
    return UserOut(username=user.username, last_login_at=user.last_login_at)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/api")


@router.get("/me", response_model=UserOut)
def me(user: UserDep) -> UserOut:
    return UserOut(username=user.username, last_login_at=user.last_login_at)
