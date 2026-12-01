"""File imports, fundamentals, earnings, corporate calendar and institutional flows (Phase 9)."""

from __future__ import annotations

import base64
import binascii
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DbDep, SettingsDep, UserDep
from app.core.clock import get_clock, to_ist
from app.core.logging import get_logger
from app.core.mode import current_mode
from app.db.models import (
    BulkBlockDeal,
    CorporateEvent,
    FinancialStatement,
    FundamentalSnapshot,
    ImportedFile,
    InstitutionalFlow,
    Instrument,
    PaperPosition,
    Shareholding,
    WatchlistItem,
)
from app.fundamentals import imports, service
from app.fundamentals.jobs import snapshot_universe
from app.market_data.universe import index_tokens

router = APIRouter(tags=["fundamentals"])
log = get_logger("api.fundamentals")


class ImportIn(BaseModel):
    kind: str
    file_name: str = Field(min_length=1, max_length=255)
    content_b64: str = Field(min_length=1)
    published_at: datetime | None = None
    symbol: str | None = Field(None, max_length=64)
    status: str = "PROVISIONAL"
    list_name: str | None = Field(None, max_length=16)
    source_note: str | None = Field(None, max_length=500)


def _recompute() -> None:
    try:
        n = snapshot_universe(to_ist(get_clock().now()).date())
        log.info("fundamentals.recomputed", companies=n)
    except Exception as e:  # background task: log, never crash the API
        log.error("fundamentals.recompute_failed", error=str(e))


def get_recompute() -> Callable[[], None]:
    """The snapshot recompute run after an import (a dependency so tests can replace it)."""
    return _recompute


RecomputeDep = Annotated[Callable[[], None], Depends(get_recompute)]


@router.get("/imports/kinds")
def import_kinds(_: UserDep) -> dict[str, str]:
    return imports.KINDS


@router.post("/imports", status_code=status.HTTP_201_CREATED)
def import_file(body: ImportIn, db: DbDep, user: UserDep, bg: BackgroundTasks,
                recompute_fn: RecomputeDep) -> dict[str, Any]:
    try:
        data = base64.b64decode(body.content_b64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "content_b64 is not valid base64") from None
    try:
        res = imports.import_file(db, body.kind, body.file_name, data, actor=user.username,
                                  mode=current_mode(db).value, published_at=body.published_at, symbol=body.symbol,
                                  status=body.status, list_name=body.list_name, source_note=body.source_note)
    except imports.ImportRejected as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from None
    if not res.get("duplicate"):
        db.commit()
        bg.add_task(recompute_fn)
    return res


@router.get("/imports")
def list_imports(db: DbDep, _: UserDep, limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
    rows = db.scalars(select(ImportedFile).order_by(ImportedFile.imported_at.desc()).limit(limit))
    return [{"id": str(f.id), "kind": f.kind, "file_name": f.file_name, "published_at": f.published_at,
             "imported_at": f.imported_at, "imported_by": f.imported_by, "size_bytes": f.size_bytes,
             "result": {k: v for k, v in f.result.items() if k != "tokens"}} for f in rows]


@router.post("/fundamentals/recompute", status_code=status.HTTP_202_ACCEPTED)
def recompute(_: UserDep, bg: BackgroundTasks, recompute_fn: RecomputeDep) -> dict[str, str]:
    bg.add_task(recompute_fn)
    return {"status": "queued"}


def _inst(db: DbDep, symbol: str) -> Instrument:
    inst: Instrument | None = db.scalar(select(Instrument).where(
        Instrument.exchange == "NSE", Instrument.segment == "NSE", Instrument.tradingsymbol == symbol.upper()))
    if inst is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{symbol} not found in the instrument master")
    return inst


@router.get("/fundamentals/{symbol}")
def fundamentals(symbol: str, db: DbDep, _: UserDep) -> dict[str, Any]:
    inst = _inst(db, symbol)
    tok = inst.instrument_token
    today = to_ist(get_clock().now()).date()
    snap = db.scalar(select(FundamentalSnapshot).where(FundamentalSnapshot.instrument_token == tok)
                     .order_by(FundamentalSnapshot.as_of.desc()).limit(1))
    book, basis = service.book_as_of(db, tok, get_clock().now())
    periods = sorted(book.flows, key=lambda k: k[1], reverse=True)
    quarters = [{"period_end": e, **book.flows[(t, e)]} for t, e in periods if t == "Q"][:8]
    years = [{"period_end": e, **book.year(e)} for t, e in periods if t == "FY"][:5]
    restated = db.scalar(select(func.count()).select_from(FinancialStatement).where(
        FinancialStatement.instrument_token == tok, FinancialStatement.version > 1)) or 0
    sh = db.execute(select(Shareholding.quarter_end, Shareholding.category, Shareholding.pct, Shareholding.pledged_pct,
                           Shareholding.published_at).where(Shareholding.instrument_token == tok)
                    .order_by(Shareholding.quarter_end.desc(), Shareholding.published_at.desc())).all()
    seen: set[tuple[date, str]] = set()
    holdings = []
    for q, cat, pct, pl, pub in sh:
        if (q, cat) in seen:
            continue
        seen.add((q, cat))
        holdings.append({"quarter_end": q, "category": cat, "pct": float(pct),
                         "pledged_pct": None if pl is None else float(pl), "published_at": pub})
    deals = [{"date": d.date, "type": d.deal_type, "client": d.client, "side": d.side, "qty": d.qty,
              "price": float(d.price)} for d in db.scalars(select(BulkBlockDeal).where(
                  BulkBlockDeal.instrument_token == tok).order_by(BulkBlockDeal.date.desc()).limit(30))]
    events = [{"date": e.event_date, "type": e.event_type, "purpose": e.purpose, "published_at": e.published_at}
              for e in db.scalars(select(CorporateEvent).where(CorporateEvent.instrument_token == tok)
                                  .order_by(CorporateEvent.event_date.desc()).limit(30))]
    bench = index_tokens(db, ["NIFTY 50"]).get("NIFTY 50")
    return {
        "symbol": inst.tradingsymbol, "basis": basis, "restated_values": restated,
        "snapshot": None if snap is None else {
            "as_of": snap.as_of, "formula_version": snap.formula_version, "ratios": snap.ratios,
            "forensic": snap.forensic, "inputs": snap.inputs, "c5": snap.score_c5, "c5_components": snap.c5_components,
            "c7": snap.score_c7, "c7_components": snap.c7_components, "notes": snap.notes},
        "quarters": quarters, "years": years, "shareholding": holdings, "deals": deals, "events": events,
        "next_results": service.next_results(db, tok, today),
        "surveillance": service.surveillance_flags(db, tok, today),
        "surveillance_lists_loaded": service.surveillance_loaded(db),
        "earnings": service.earnings_history(db, tok, bench, today),
    }


@router.get("/events/calendar")
def calendar(db: DbDep, _: UserDep, days: int = Query(30, ge=1, le=180)) -> dict[str, Any]:
    today = to_ist(get_clock().now()).date()
    held = set(db.scalars(select(PaperPosition.instrument_token).where(PaperPosition.qty != 0)))
    watch = set(db.scalars(select(WatchlistItem.instrument_token)))
    rows = db.scalars(select(CorporateEvent).where(CorporateEvent.event_date >= today,
                                                   CorporateEvent.event_date <= today + timedelta(days=days))
                      .order_by(CorporateEvent.event_date, CorporateEvent.symbol)).all()
    events = []
    for e in rows:
        n, exact = service.trading_days_between(db, today, e.event_date)
        events.append({"date": e.event_date, "symbol": e.symbol, "type": e.event_type, "purpose": e.purpose,
                       "trading_days": n, "exact": exact, "held": e.instrument_token in held,
                       "watchlisted": e.instrument_token in watch})
    return {"from": today, "days": days, "events": events,
            "loaded": db.scalar(select(func.count()).select_from(CorporateEvent)) or 0,
            "note": "Company events only, from the files you import. Macro dates (RBI MPC, Budget, Fed) are not yet "
                    "in the calendar."}


@router.get("/flows/institutional")
def flows(db: DbDep, _: UserDep, settings: SettingsDep, days: int = Query(60, ge=1, le=730)) -> dict[str, Any]:
    today = to_ist(get_clock().now()).date()
    rows = db.scalars(select(InstitutionalFlow).where(InstitutionalFlow.date >= today - timedelta(days=days))
                      .order_by(InstitutionalFlow.date)).all()
    best: dict[tuple[date, str, str], InstitutionalFlow] = {}
    for r in rows:  # FINAL supersedes PROVISIONAL for the same day
        k = (r.date, r.category, r.segment)
        if k not in best or (best[k].status == "PROVISIONAL" and r.status == "FINAL"):
            best[k] = r
    series = [{"date": r.date, "category": r.category, "segment": r.segment, "buy_cr": float(r.buy_cr),
               "sell_cr": float(r.sell_cr), "net_cr": float(r.net_cr), "status": r.status,
               "published_at": r.published_at} for r in sorted(best.values(), key=lambda x: (x.date, x.category))]
    totals: dict[str, float] = {}
    for r in best.values():
        if r.segment == "CASH":
            totals[r.category] = round(totals.get(r.category, 0.0) + float(r.net_cr), 2)
    latest = db.scalar(select(func.max(InstitutionalFlow.date)))
    return {"series": series, "net_totals_cr": totals, "days": days, "latest_on_file": latest,
            "note": "End-of-day data from the files you import; labelled PROVISIONAL or FINAL as published."}

