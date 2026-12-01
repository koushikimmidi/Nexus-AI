"""Import official files into point-in-time tables (decision D4: you download, NEXUS imports).

Every file is registered by content hash (a second import of the same bytes is a no-op), stamped with the moment it
became public (``published_at``; defaults to the import time, which can only make data look *later* than it was,
never earlier), and audited. Statements are versioned: a different value for the same period and line item is stored
as a new version (restatement); reads pick the latest version published by the as-of moment.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.core.clock import get_clock, to_ist
from app.core.config import REPO_ROOT
from app.db.models import (
    BulkBlockDeal,
    CorporateEvent,
    FinancialStatement,
    ImportedFile,
    InstitutionalFlow,
    Shareholding,
    SurveillanceEntry,
)
from app.fundamentals import parsers as p
from app.market_data.universe import nse_equity_tokens

XBRL_MAP = REPO_ROOT / "config" / "fundamentals" / "xbrl_map.yaml"
MAX_BYTES = 20 * 1024 * 1024
KINDS = {
    "results_xbrl": "Financial results XBRL (NSE/BSE filing)",
    "statements_csv": "Financial statements (NEXUS CSV template)",
    "shareholding": "Shareholding pattern (CSV template)",
    "fii_dii": "FII/DII daily activity (NSE CSV, ₹ crore)",
    "bulk_deals": "Bulk deals (NSE CSV)",
    "block_deals": "Block deals (NSE CSV)",
    "surveillance": "Surveillance list snapshot (ASM/GSM/ESM/T2T/SUSPENDED)",
    "corporate_events": "Board meetings / corporate events (NSE CSV or template)",
}
SURVEILLANCE_LISTS = {"ASM", "GSM", "ESM", "T2T", "SUSPENDED", "FO_BAN"}


class ImportRejected(ValueError):
    pass


def import_file(db: Session, kind: str, file_name: str, data: bytes, *, actor: str, mode: str,
                published_at: datetime | None = None, symbol: str | None = None, status: str = "PROVISIONAL",
                list_name: str | None = None, source_note: str | None = None) -> dict[str, Any]:
    if kind not in KINDS:
        raise ImportRejected(f"unknown kind {kind!r}; one of {sorted(KINDS)}")
    if not data:
        raise ImportRejected("empty file")
    if len(data) > MAX_BYTES:
        raise ImportRejected(f"file larger than {MAX_BYTES // (1024 * 1024)} MB")
    now = get_clock().now()
    pub = published_at or now
    if pub.tzinfo is None:
        raise ImportRejected("published_at must include a timezone")
    if pub > now + timedelta(minutes=5):
        raise ImportRejected("published_at is in the future")
    digest = hashlib.sha256(data).hexdigest()
    prev = db.scalar(select(ImportedFile).where(ImportedFile.content_hash == digest))
    fid = uuid.uuid4()
    if prev is not None:
        return {**prev.result, "duplicate": True, "file_id": str(prev.id),
                "note": f"identical file already imported on {to_ist(prev.imported_at):%Y-%m-%d %H:%M} IST"}

    try:
        if kind in ("results_xbrl", "statements_csv"):
            result = _statements(db, kind, data, fid, pub, symbol)
        elif kind == "shareholding":
            result = _shareholding(db, data, fid, pub)
        elif kind == "fii_dii":
            result = _flows(db, data, fid, pub, status)
        elif kind in ("bulk_deals", "block_deals"):
            result = _deals(db, data, fid, pub, "BULK" if kind == "bulk_deals" else "BLOCK")
        elif kind == "surveillance":
            result = _surveillance(db, data, fid, pub, (list_name or "").upper())
        else:
            result = _events(db, data, fid, pub)
    except p.ParseError as e:
        raise ImportRejected(str(e)) from None
    except UnicodeDecodeError:
        raise ImportRejected("file is not UTF-8 text") from None

    result.update(kind=kind, file_name=file_name, published_at=pub.isoformat())
    db.add(ImportedFile(id=fid, kind=kind, file_name=file_name[:255], content_hash=digest, size_bytes=len(data),
                        source_note=source_note, published_at=pub, imported_at=now, imported_by=actor, result=result))
    audit.append(db, actor=actor, action="file_imported", entity="imported_files", entity_id=str(fid), mode=mode,
                 after={k: v for k, v in result.items() if k not in ("errors", "unmapped", "warnings")}
                 | {"sha256": digest, "errors": len(result.get("errors", []))})
    db.flush()
    return {**result, "duplicate": False, "file_id": str(fid)}


def _tokens(db: Session, symbols: set[str]) -> dict[str, int]:
    return nse_equity_tokens(db, sorted(symbols)) if symbols else {}


def _statements(db: Session, kind: str, data: bytes, fid: uuid.UUID, pub: datetime,
                symbol: str | None) -> dict[str, Any]:
    if kind == "results_xbrl":
        e2i, meta = p.load_xbrl_map(XBRL_MAP)
        parsed = p.parse_xbrl(data, e2i, meta)
        sym = (symbol or parsed.facts[0].symbol or "").upper()
        if not sym:
            raise ImportRejected("the filing names no NSE symbol; pass symbol")
        for f in parsed.facts:
            f.symbol = sym
    else:
        parsed = p.parse_statements_csv(data)
    toks = _tokens(db, {f.symbol for f in parsed.facts if f.symbol})
    unresolved = sorted({f.symbol for f in parsed.facts if f.symbol and f.symbol not in toks})
    inserted = restated = unchanged = 0
    touched: set[int] = set()
    for f in parsed.facts:
        tok = toks.get(f.symbol or "")
        if tok is None:
            continue
        key = (FinancialStatement.instrument_token == tok, FinancialStatement.period_end == f.period_end,
               FinancialStatement.period_type == f.period_type, FinancialStatement.consolidated == f.consolidated,
               FinancialStatement.line_item == f.line_item)
        latest = db.scalar(select(FinancialStatement).where(*key).order_by(FinancialStatement.version.desc()).limit(1))
        if latest is not None:
            if latest.published_at > pub:
                # A back-dated import must not slip in "before" a version we already hold.
                raise ImportRejected(f"{f.symbol} {f.line_item} {f.period_end}: published_at precedes the stored "
                                     f"version ({latest.published_at.isoformat()}); import files in publication order")
            if abs(float(latest.value) - f.value) <= max(0.5, 1e-9 * abs(f.value)):
                unchanged += 1
                continue
        version = 1 if latest is None else latest.version + 1
        db.add(FinancialStatement(instrument_token=tok, period_start=f.period_start, period_end=f.period_end,
                                  period_type=f.period_type, consolidated=f.consolidated, line_item=f.line_item,
                                  value=round(f.value, 4), version=version, published_at=pub, source_file_id=fid,
                                  created_at=get_clock().now()))
        db.flush()
        inserted += latest is None
        restated += latest is not None
        touched.add(tok)
    return {"facts": len(parsed.facts), "inserted": inserted, "restated": restated, "unchanged": unchanged,
            "unresolved": unresolved, "unmapped": parsed.unmapped[:200], "skipped": parsed.skipped[:50],
            "errors": parsed.errors, "warnings": parsed.warnings, "tokens": sorted(touched)}


def _shareholding(db: Session, data: bytes, fid: uuid.UUID, pub: datetime) -> dict[str, Any]:
    parsed = p.parse_shareholding(data)
    toks = _tokens(db, {r["symbol"] for r in parsed.rows})
    n = 0
    for r in parsed.rows:
        tok = toks.get(r["symbol"])
        if tok is None:
            continue
        exists = db.scalar(select(func.count()).select_from(Shareholding).where(
            Shareholding.instrument_token == tok, Shareholding.quarter_end == r["quarter_end"],
            Shareholding.category == r["category"], Shareholding.published_at == pub))
        if exists:
            continue
        db.add(Shareholding(instrument_token=tok, quarter_end=r["quarter_end"], category=r["category"], pct=r["pct"],
                            pledged_pct=r["pledged_pct"], published_at=pub, source_file_id=fid))
        db.flush()
        n += 1
    return {"rows": len(parsed.rows), "inserted": n, "errors": parsed.errors,
            "unresolved": sorted({r["symbol"] for r in parsed.rows} - set(toks)), "tokens": sorted(set(toks.values()))}


def _flows(db: Session, data: bytes, fid: uuid.UUID, pub: datetime, status: str) -> dict[str, Any]:
    parsed = p.parse_flows(data, status.upper())
    n = dup = 0
    for r in parsed.rows:
        exists = db.scalar(select(func.count()).select_from(InstitutionalFlow).where(
            InstitutionalFlow.date == r["date"], InstitutionalFlow.category == r["category"],
            InstitutionalFlow.segment == r["segment"], InstitutionalFlow.status == r["status"]))
        if exists:
            dup += 1
            continue
        db.add(InstitutionalFlow(**r, published_at=pub, source_file_id=fid))
        db.flush()
        n += 1
    return {"rows": len(parsed.rows), "inserted": n, "already_held": dup, "errors": parsed.errors}


def _deals(db: Session, data: bytes, fid: uuid.UUID, pub: datetime, deal_type: str) -> dict[str, Any]:
    parsed = p.parse_deals(data, deal_type)
    toks = _tokens(db, {r["symbol"] for r in parsed.rows})
    n = dup = 0
    for r in parsed.rows:
        exists = db.scalar(select(func.count()).select_from(BulkBlockDeal).where(
            BulkBlockDeal.date == r["date"], BulkBlockDeal.symbol == r["symbol"],
            BulkBlockDeal.deal_type == r["deal_type"], BulkBlockDeal.client == r["client"],
            BulkBlockDeal.side == r["side"], BulkBlockDeal.qty == r["qty"], BulkBlockDeal.price == r["price"]))
        if exists:
            dup += 1
            continue
        db.add(BulkBlockDeal(**r, instrument_token=toks.get(r["symbol"]), published_at=pub, source_file_id=fid))
        db.flush()
        n += 1
    return {"rows": len(parsed.rows), "inserted": n, "already_held": dup, "errors": parsed.errors,
            "unresolved": sorted({r["symbol"] for r in parsed.rows} - set(toks)), "tokens": sorted(set(toks.values()))}


def _surveillance(db: Session, data: bytes, fid: uuid.UUID, pub: datetime, list_name: str) -> dict[str, Any]:
    """The file is the complete current list: symbols that disappeared are closed (valid_to), new ones opened."""
    if list_name not in SURVEILLANCE_LISTS:
        raise ImportRejected(f"list_name must be one of {sorted(SURVEILLANCE_LISTS)}")
    parsed = p.parse_surveillance(data)
    if not parsed.rows:
        raise ImportRejected("no symbols in file (an empty list must be stated explicitly; refusing to clear it)")
    as_of = to_ist(pub).date()
    toks = _tokens(db, {r["symbol"] for r in parsed.rows})
    current = {s.symbol: s for s in db.scalars(select(SurveillanceEntry).where(
        SurveillanceEntry.list_name == list_name, SurveillanceEntry.valid_to.is_(None)))}
    incoming = {r["symbol"]: r for r in parsed.rows}
    opened = closed = changed = 0
    for sym, s in current.items():
        r = incoming.get(sym)
        if r is None or (r["stage"] or None) != s.stage:
            s.valid_to = as_of - timedelta(days=1) if s.valid_from < as_of else as_of
            closed += r is None
            changed += r is not None
    for sym, r in incoming.items():
        cur = current.get(sym)
        if cur is not None and (r["stage"] or None) == cur.stage:
            continue
        db.add(SurveillanceEntry(instrument_token=toks.get(sym), symbol=sym, list_name=list_name, stage=r["stage"],
                                 valid_from=as_of, published_at=pub, source_file_id=fid))
        opened += cur is None
    return {"list": list_name, "rows": len(parsed.rows), "opened": opened, "closed": closed, "stage_changes": changed,
            "errors": parsed.errors, "unresolved": sorted(set(incoming) - set(toks)),
            "tokens": sorted(set(toks.values()))}


def _events(db: Session, data: bytes, fid: uuid.UUID, pub: datetime) -> dict[str, Any]:
    parsed = p.parse_events(data)
    toks = _tokens(db, {r["symbol"] for r in parsed.rows})
    n = dup = 0
    by_type: dict[str, int] = {}
    for r in parsed.rows:
        exists = db.scalar(select(func.count()).select_from(CorporateEvent).where(
            CorporateEvent.symbol == r["symbol"], CorporateEvent.event_type == r["event_type"],
            CorporateEvent.event_date == r["event_date"]))
        if exists:
            dup += 1
            continue
        db.add(CorporateEvent(**r, instrument_token=toks.get(r["symbol"]), published_at=pub, source_file_id=fid))
        db.flush()
        n += 1
        by_type[r["event_type"]] = by_type.get(r["event_type"], 0) + 1
    return {"rows": len(parsed.rows), "inserted": n, "already_held": dup, "by_type": by_type, "errors": parsed.errors,
            "unresolved": sorted({r["symbol"] for r in parsed.rows} - set(toks)), "tokens": sorted(set(toks.values()))}
