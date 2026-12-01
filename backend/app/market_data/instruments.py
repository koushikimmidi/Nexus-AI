"""Daily instrument-master sync from Kite (NSE cash, NFO, CDS, MCX).

Instruments are never deleted: an NSE instrument missing from today's master gets ``delisted_at`` so historical
references stay valid (survivorship-bias awareness, spec §26). Changes to symbol/name/lot/tick are recorded in
``instrument_history``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.brokers.kite.gateway import KiteGateway
from app.core.clock import get_clock
from app.core.logging import get_logger
from app.db.models import Instrument, InstrumentHistory

log = get_logger(__name__)
SYNC_EXCHANGES = ("NSE", "NFO", "CDS", "MCX")  # CDS/MCX for USDINR and commodity futures (Phase 3)
TRACKED = ("tradingsymbol", "name", "lot_size", "tick_size")
# Refuse to mark delistings if the new master is suspiciously small (truncated download).
MIN_FRACTION_FOR_DELIST = 0.9


@dataclass
class SyncResult:
    exchange: str
    received: int = 0
    inserted: int = 0
    changed: int = 0
    delisted: int = 0
    warnings: list[str] = field(default_factory=list)


def _same(a: Any, b: Any) -> bool:
    """Compare tracked fields; Decimals numerically (DB returns 0.0500 for Kite's 0.05)."""
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        return Decimal(str(a)) == Decimal(str(b))
    return bool(a == b)


def _norm(row: dict[str, Any]) -> dict[str, Any]:
    expiry = row.get("expiry")
    return {
        "instrument_token": int(row["instrument_token"]),
        "exchange_token": int(row["exchange_token"]),
        "tradingsymbol": str(row["tradingsymbol"]),
        "name": (str(row["name"]) or None) if row.get("name") else None,
        "exchange": str(row["exchange"]),
        "segment": str(row["segment"]),
        "instrument_type": str(row["instrument_type"]),
        "lot_size": int(row["lot_size"]),
        "tick_size": Decimal(str(row["tick_size"])),
        "expiry": expiry if isinstance(expiry, date) and not isinstance(expiry, datetime) else None,
        "strike": Decimal(str(row["strike"])) if row.get("strike") else None,
    }


def apply_master(db: Session, exchange: str, rows: list[dict[str, Any]], now: datetime) -> SyncResult:
    res = SyncResult(exchange=exchange, received=len(rows))
    existing = {i.instrument_token: i for i in db.scalars(select(Instrument).where(Instrument.exchange == exchange))}
    seen: set[int] = set()
    batch: list[dict[str, Any]] = []
    for raw in rows:
        r = _norm(raw)
        tok = r["instrument_token"]
        seen.add(tok)
        old = existing.get(tok)
        if old is None:
            res.inserted += 1
        else:
            for f in TRACKED:
                if not _same(getattr(old, f), r[f]):
                    res.changed += 1
                    db.add(InstrumentHistory(instrument_token=tok, field=f, old=str(getattr(old, f)),
                                             new=str(r[f]), effective_at=now, source="kite_master"))
        batch.append({**r, "first_seen_at": now, "last_seen_at": now, "delisted_at": None})
    for i in range(0, len(batch), 2000):
        chunk = batch[i : i + 2000]
        stmt = insert(Instrument).values(chunk)
        db.execute(stmt.on_conflict_do_update(
            index_elements=["instrument_token"],
            set_={k: stmt.excluded[k] for k in (*TRACKED, "exchange_token", "segment", "instrument_type", "expiry",
                                                "strike", "last_seen_at", "delisted_at")},
        ))

    active_before = [t for t, i in existing.items() if i.delisted_at is None]
    missing = [t for t in active_before if t not in seen]
    if exchange == "NSE" and missing:
        if active_before and len(seen) < MIN_FRACTION_FOR_DELIST * len(active_before):
            res.warnings.append(f"master looks truncated ({len(seen)} vs {len(active_before)}); delistings skipped")
        else:
            db.execute(update(Instrument).where(Instrument.instrument_token.in_(missing)).values(delisted_at=now))
            res.delisted = len(missing)
    return res


def sync_instruments(db: Session, gw: KiteGateway, mode: str) -> list[SyncResult]:
    now = get_clock().now()
    results = []
    for ex in SYNC_EXCHANGES:
        rows = gw.instruments(ex)
        r = apply_master(db, ex, rows, now)
        results.append(r)
        log.info("instruments.synced", exchange=ex, received=r.received, inserted=r.inserted, changed=r.changed,
                 delisted=r.delisted, warnings=r.warnings)
    audit.append(db, actor="system", action="instruments_synced", entity="instruments", mode=mode,
                 after={r.exchange: {"received": r.received, "inserted": r.inserted, "changed": r.changed,
                                     "delisted": r.delisted} for r in results})
    return results
