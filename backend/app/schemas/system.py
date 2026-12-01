from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.core.mode import Mode

HealthStatus = Literal["ok", "degraded", "down", "not_configured"]


class ComponentHealth(BaseModel):
    name: str
    status: HealthStatus
    checked_at: datetime
    detail: str
    latency_ms: float | None = None
    phase: int | None = Field(None, description="Roadmap phase that delivers this component, if not built yet")


class HealthReport(BaseModel):
    overall: HealthStatus
    mode: Mode
    components: list[ComponentHealth]


class Liveness(BaseModel):
    status: Literal["ok"] = "ok"
    service: str = "nexus-api"
    version: str


class ModeOut(BaseModel):
    mode: Mode
    live_locked: bool
    lock_reasons: list[str]


class ModeChangeIn(BaseModel):
    mode: Mode
    reason: str = Field(min_length=5, max_length=500)
    totp: str = Field(min_length=6, max_length=8)
    confirm: Literal["I UNDERSTAND"]


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    totp: str = Field(min_length=6, max_length=8)


class UserOut(BaseModel):
    username: str
    last_login_at: datetime | None


class SessionOut(BaseModel):
    date: date
    type: str
    open_ist: datetime
    close_ist: datetime


class CalendarToday(BaseModel):
    date_ist: date
    status: Literal["ok", "unavailable"]
    is_trading_day: bool | None
    holiday: str | None
    session: SessionOut | None
    market_open_now: bool | None
    next_trading_day: date | None
    years_loaded: list[int]
    detail: str
