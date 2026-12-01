"""The single source of "now".

Every module asks ``get_clock().now()`` instead of calling ``datetime.now()``. Backtests and replays install a
``SimulatedClock``, which makes look-ahead structurally impossible for code that respects it (spec §2.7, §26).
All times are timezone-aware UTC; IST is for display and calendar logic only.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class SimulatedClock:
    """Deterministic clock that only moves forward."""

    def __init__(self, start: datetime) -> None:
        self._now = _require_aware(start).astimezone(UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> datetime:
        if delta < timedelta(0):
            raise ValueError("SimulatedClock cannot move backwards")
        self._now += delta
        return self._now

    def set(self, when: datetime) -> datetime:
        when = _require_aware(when).astimezone(UTC)
        if when < self._now:
            raise ValueError("SimulatedClock cannot move backwards")
        self._now = when
        return self._now


def _require_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("naive datetimes are not allowed; use timezone-aware UTC")
    return dt


_clock: Clock = SystemClock()


def get_clock() -> Clock:
    return _clock


def set_clock(clock: Clock) -> None:
    global _clock
    _clock = clock


def to_ist(dt: datetime) -> datetime:
    return _require_aware(dt).astimezone(IST)
