"""Point-in-time index membership.

Constituent lists come from NSE Indices' official CSV (e.g. ind_nifty500list.csv on niftyindices.com). Per
decision D4, NEXUS does not download it automatically: you download it in your browser and import it with
``python -m app.cli import-constituents``. Each import closes memberships that disappeared (``valid_to``) and opens
new ones (``valid_from``), so the table becomes a point-in-time history going forward.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.db.models import IndexConstituent, Instrument

REQUIRED = {"Symbol"}


@dataclass
class ImportResult:
    index_name: str
    rows: int = 0
    added: int = 0
    removed: int = 0
    unchanged: int = 0
    unresolved: list[str] = field(default_factory=list)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = {c.strip() for c in reader.fieldnames or []}
        if not cols >= REQUIRED:
            raise ValueError(f"CSV must have columns {sorted(REQUIRED)}; found {sorted(cols)}")
        rows = [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in reader]
    rows = [r for r in rows if r.get("Symbol") and r.get("Series", "EQ") in ("EQ", "BE", "")]
    if not rows:
        raise ValueError("CSV has no constituent rows")
    return rows


def nse_equity_tokens(db: Session, symbols: list[str]) -> dict[str, int]:
    q = select(Instrument.tradingsymbol, Instrument.instrument_token).where(
        Instrument.exchange == "NSE", Instrument.segment == "NSE", Instrument.instrument_type == "EQ",
        Instrument.tradingsymbol.in_(symbols),
    )
    return {s: t for s, t in db.execute(q).all()}


def index_tokens(db: Session, symbols: list[str]) -> dict[str, int]:
    q = select(Instrument.tradingsymbol, Instrument.instrument_token).where(
        Instrument.exchange == "NSE", Instrument.segment == "INDICES", Instrument.tradingsymbol.in_(symbols)
    )
    return {s: t for s, t in db.execute(q).all()}


def import_constituents(
    db: Session, index_name: str, path: Path, source_url: str, as_of: date, mode: str
) -> ImportResult:
    rows = _read_csv(path)
    res = ImportResult(index_name=index_name, rows=len(rows))
    by_symbol = {r["Symbol"]: r for r in rows}
    tokens = nse_equity_tokens(db, list(by_symbol))
    res.unresolved = sorted(s for s in by_symbol if s not in tokens)

    current = {c.tradingsymbol: c for c in db.scalars(
        select(IndexConstituent).where(IndexConstituent.index_name == index_name, IndexConstituent.valid_to.is_(None))
    )}
    for sym, c in current.items():
        if sym not in by_symbol:
            c.valid_to = as_of - timedelta(days=1)
            res.removed += 1
        else:
            res.unchanged += 1
            if c.instrument_token is None and sym in tokens:
                c.instrument_token = tokens[sym]
    for sym, r in by_symbol.items():
        if sym in current:
            continue
        db.add(IndexConstituent(
            index_name=index_name, tradingsymbol=sym, isin=r.get("ISIN Code") or None,
            company_name=r.get("Company Name") or None, industry=r.get("Industry") or None,
            instrument_token=tokens.get(sym), valid_from=as_of, valid_to=None, source=source_url, published_at=as_of,
        ))
        res.added += 1
    audit.append(db, actor="cli", action="constituents_imported", entity="index_constituents", entity_id=index_name,
                 mode=mode, after={"rows": res.rows, "added": res.added, "removed": res.removed,
                                   "unresolved": res.unresolved[:50], "as_of": as_of.isoformat(), "source": source_url})
    return res


def members_on(db: Session, index_name: str, on: date) -> list[tuple[str, int]]:
    """(symbol, instrument_token) of members valid on ``on`` that resolve to an instrument."""
    q = select(IndexConstituent.tradingsymbol, IndexConstituent.instrument_token).where(
        IndexConstituent.index_name == index_name,
        IndexConstituent.valid_from <= on,
        or_(IndexConstituent.valid_to.is_(None), IndexConstituent.valid_to >= on),
        IndexConstituent.instrument_token.is_not(None),
    )
    return [(s, int(t)) for s, t in db.execute(q).all() if t is not None]
