"""Mirror the verified YAML calendar files into the ``trading_calendar`` table (idempotent upsert)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import yaml
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.calendar import CalendarFile, TradingCalendar
from app.db.models import TradingCalendarDay


def sync_calendar(session: Session, directory: Path) -> int:
    cal = TradingCalendar.load_dir(directory)
    rows = 0
    for year in cal.years:
        f = CalendarFile.model_validate(
            yaml.safe_load((directory / f"nse_{year}.yaml").read_text(encoding="utf-8"))
        )
        d = date(year, 1, 1)
        while d.year == year:
            s = cal.session(d)
            values = {
                "exchange": "NSE",
                "date": d,
                "is_trading_day": s is not None,
                "session_type": s.type if s else None,
                "open_at": s.open_ist if s else None,
                "close_at": s.close_ist if s else None,
                "note": cal.holiday_name(d),
                "source_url": str(f.source_url),
                "verified_on": f.verified_on,
            }
            stmt = insert(TradingCalendarDay).values(**values)
            session.execute(stmt.on_conflict_do_update(index_elements=["exchange", "date"], set_=values))
            rows += 1
            d += timedelta(days=1)
    return rows
