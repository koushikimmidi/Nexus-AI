"""NSE trading calendar.

Holidays and special sessions are **data**, loaded from ``config/calendar/nse_<year>.yaml`` files that cite the
official NSE circular they were copied from. Nothing is hardcoded and nothing is guessed: if a year's file is
missing, ``is_trading_day`` raises ``CalendarUnavailable`` and the scheduler refuses to run market jobs
(spec §33: "never hardcode a fixed schedule without the calendar").
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, HttpUrl, model_validator

from app.core.clock import IST

SessionType = Literal["regular", "muhurat", "special"]


class CalendarUnavailable(LookupError):
    """Raised when asked about a year for which no verified calendar file is loaded."""


class Holiday(BaseModel):
    date: date
    name: str


class SpecialSession(BaseModel):
    date: date
    type: Literal["muhurat", "special"]
    open: time
    close: time
    note: str = ""


class SessionTimes(BaseModel):
    open: time
    close: time


class CalendarFile(BaseModel):
    exchange: Literal["NSE"]
    year: int = Field(ge=2000, le=2100)
    source_url: HttpUrl
    verified_on: date
    regular_session: SessionTimes
    holidays: list[Holiday] = []
    special_sessions: list[SpecialSession] = []

    @model_validator(mode="after")
    def _dates_in_year(self) -> CalendarFile:
        for d in [h.date for h in self.holidays] + [s.date for s in self.special_sessions]:
            if d.year != self.year:
                raise ValueError(f"{d} is outside calendar year {self.year}")
        return self


class Session(BaseModel):
    date: date
    type: SessionType
    open_ist: datetime
    close_ist: datetime


class TradingCalendar:
    def __init__(self, files: Iterable[CalendarFile]) -> None:
        self._files: dict[int, CalendarFile] = {}
        for f in files:
            if f.year in self._files:
                raise ValueError(f"duplicate calendar for {f.year}")
            self._files[f.year] = f
        self._holidays = {h.date: h.name for f in self._files.values() for h in f.holidays}
        self._special = {s.date: s for f in self._files.values() for s in f.special_sessions}

    @classmethod
    def load_dir(cls, directory: Path) -> TradingCalendar:
        files = []
        for path in sorted(directory.glob("nse_[0-9][0-9][0-9][0-9].yaml")):
            files.append(CalendarFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))))
        return cls(files)

    @property
    def years(self) -> list[int]:
        return sorted(self._files)

    def covers(self, d: date) -> bool:
        return d.year in self._files

    def _file(self, d: date) -> CalendarFile:
        try:
            return self._files[d.year]
        except KeyError:
            raise CalendarUnavailable(f"no verified NSE calendar loaded for {d.year}") from None

    def holiday_name(self, d: date) -> str | None:
        self._file(d)
        return self._holidays.get(d)

    def session(self, d: date) -> Session | None:
        """Trading session for ``d`` in IST, or ``None`` if the market is closed."""
        f = self._file(d)
        special = self._special.get(d)
        if special is not None:
            return Session(
                date=d,
                type=special.type,
                open_ist=datetime.combine(d, special.open, IST),
                close_ist=datetime.combine(d, special.close, IST),
            )
        if d.weekday() >= 5 or d in self._holidays:
            return None
        return Session(
            date=d,
            type="regular",
            open_ist=datetime.combine(d, f.regular_session.open, IST),
            close_ist=datetime.combine(d, f.regular_session.close, IST),
        )

    def is_trading_day(self, d: date) -> bool:
        return self.session(d) is not None

    def next_trading_day(self, d: date, max_days: int = 15) -> date:
        cur = d
        for _ in range(max_days):
            cur += timedelta(days=1)
            if self.is_trading_day(cur):
                return cur
        raise CalendarUnavailable(f"no trading day within {max_days} days after {d}")

    def is_market_open(self, at: datetime) -> bool:
        local = at.astimezone(IST)
        s = self.session(local.date())
        return s is not None and s.open_ist <= local < s.close_ist
