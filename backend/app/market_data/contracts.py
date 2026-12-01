"""Front-month futures used as macro inputs (USDINR on CDS, crude/gas/metals on MCX), resolved daily from the
Kite instrument master. Continuous (rolled) series are built in Phase 4; Phase 3 stores each contract's own bars."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Instrument


@dataclass(frozen=True)
class FrontContract:
    exchange: str
    name: str
    instrument_token: int
    tradingsymbol: str
    expiry: date


def front_month(db: Session, exchange: str, name: str, on: date) -> FrontContract | None:
    row = db.scalars(
        select(Instrument)
        .where(Instrument.exchange == exchange, Instrument.name == name, Instrument.instrument_type == "FUT",
               Instrument.expiry.is_not(None), Instrument.expiry >= on, Instrument.delisted_at.is_(None))
        .order_by(Instrument.expiry)
        .limit(1)
    ).first()
    if row is None or row.expiry is None:
        return None
    return FrontContract(exchange, name, row.instrument_token, row.tradingsymbol, row.expiry)
