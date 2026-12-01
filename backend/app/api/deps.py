from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status
from redis import Redis
from sqlalchemy.orm import Session

from app.core.calendar import TradingCalendar
from app.core.config import Settings, get_settings
from app.core.security import InvalidSession, decode_session_token
from app.db.models import User
from app.db.session import get_session

SESSION_COOKIE = "nexus_session"


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, socket_timeout=2, socket_connect_timeout=2)


@lru_cache
def get_calendar() -> TradingCalendar:
    return TradingCalendar.load_dir(get_settings().calendar_dir)


SettingsDep = Annotated[Settings, Depends(get_settings)]
DbDep = Annotated[Session, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]
CalendarDep = Annotated[TradingCalendar, Depends(get_calendar)]


def current_user(
    db: DbDep, settings: SettingsDep, nexus_session: Annotated[str | None, Cookie()] = None
) -> User:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated")
    if not nexus_session:
        raise unauthorized
    try:
        user_id = decode_session_token(settings.secret_key.get_secret_value(), nexus_session)
    except InvalidSession:
        raise unauthorized from None
    user = db.get(User, user_id)
    if user is None:
        raise unauthorized
    return user


UserDep = Annotated[User, Depends(current_user)]
