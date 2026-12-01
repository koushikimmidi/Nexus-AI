"""Daily fundamental snapshots for the universe (after the close, and after each file import)."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models import BulkBlockDeal, FinancialStatement, Shareholding
from app.db.session import new_session
from app.fundamentals import service
from app.market_data.universe import members_on

log = get_logger("jobs.fundamentals")


def universe_tokens(db: Session, day: date) -> list[int]:
    toks = {t for _, t in members_on(db, get_settings().stream_index, day)}
    toks |= set(db.scalars(select(FinancialStatement.instrument_token).distinct()))
    toks |= set(db.scalars(select(Shareholding.instrument_token).distinct()))
    toks |= {t for t in db.scalars(select(BulkBlockDeal.instrument_token).distinct()) if t is not None}
    return sorted(toks)


def snapshot_universe(day: date) -> int:
    with new_session() as db:
        n = service.run(db, universe_tokens(db, day), day)
        db.commit()
    log.info("fundamentals.snapshots", day=day.isoformat(), companies=n)
    return n
