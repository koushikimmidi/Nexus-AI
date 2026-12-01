"""Knowledge-graph storage (spec §8): entities, relationships and the claims that evidence them.

A relationship is *verified* only when at least one of its claims is verified. Exchange classifications (index files)
are official and stored as verified claims; manual and AI-extracted claims start ``pending`` and are excluded from
decisions until you verify them (spec §8.3).
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.core.clock import get_clock
from app.db.models import Instrument, KgClaim, KgEntity, KgRelationship

REL_TYPES = {
    "BELONGS_TO", "INPUT_COST_EXPOSURE", "REVENUE_EXPOSURE", "CURRENCY_EXPOSURE", "REGULATED_BY",
    "POLICY_SENSITIVE_TO", "SUPPLIES_TO", "CUSTOMER_OF", "COMPETES_WITH", "GLOBAL_PEER_OF", "PART_OF_GROUP",
    "RATE_SENSITIVITY", "OWNS",
}
ENTITY_TYPES = {"company", "industry", "theme", "index", "commodity", "currency", "country", "regulator", "sector",
                "factor", "organisation", "facility", "brand", "group", "segment"}
UNITS = {"pct_revenue", "pct_cost", "pct_assets", "flag", "inr_cr", "count"}


class GraphError(ValueError):
    pass


def norm_key(s: str) -> str:
    return re.sub(r"[^a-z0-9&+]+", "_", s.strip().lower()).strip("_")[:128]


def entity(db: Session, type_: str, key: str, name: str | None = None, token: int | None = None,
           aliases: list[str] | None = None) -> KgEntity:
    if type_ not in ENTITY_TYPES:
        raise GraphError(f"entity type {type_!r} not one of {sorted(ENTITY_TYPES)}")
    k = key if type_ in ("company", "industry", "index") else norm_key(key)
    e = db.scalar(select(KgEntity).where(KgEntity.type == type_, KgEntity.key == k))
    if e is None:
        e = KgEntity(type=type_, key=k, name=name or key, aliases=sorted(set(aliases or [])), instrument_token=token,
                     created_at=get_clock().now())
        db.add(e)
        db.flush()
    else:
        if token and not e.instrument_token:
            e.instrument_token = token
        if aliases and set(aliases) - set(e.aliases or []):
            e.aliases = sorted(set(e.aliases or []) | set(aliases))
    return e


def relationship(db: Session, src: KgEntity, dst: KgEntity, type_: str, source_kind: str, *,
                 weight: float | None = None, unit: str | None = None, valid_from: date | None = None,
                 valid_to: date | None = None) -> KgRelationship:
    if type_ not in REL_TYPES:
        raise GraphError(f"relationship {type_!r} not one of {sorted(REL_TYPES)}")
    if unit is not None and unit not in UNITS:
        raise GraphError(f"unit {unit!r} not one of {sorted(UNITS)}")
    now = get_clock().now()
    r = db.scalar(select(KgRelationship).where(
        KgRelationship.from_id == src.id, KgRelationship.to_id == dst.id, KgRelationship.type == type_,
        KgRelationship.source_kind == source_kind, KgRelationship.unit.is_(unit) if unit is None
        else KgRelationship.unit == unit))
    if r is None:
        r = KgRelationship(from_id=src.id, to_id=dst.id, type=type_, weight=weight, unit=unit, valid_from=valid_from,
                           valid_to=valid_to, confidence=0.0, verified=False, source_kind=source_kind,
                           created_at=now, updated_at=now)
        db.add(r)
        db.flush()
    else:
        if weight is not None:
            r.weight = weight
        r.valid_to = valid_to
        r.updated_at = now
    return r


def add_claim(db: Session, rel: KgRelationship, source_kind: str, source_ref: str, confidence: float, *,
              page: int | None = None, quote: str | None = None, status: str = "pending",
              extractor_version: str | None = None) -> KgClaim:
    existing = db.scalar(select(KgClaim).where(KgClaim.rel_id == rel.id, KgClaim.source_ref == source_ref,
                                               KgClaim.page.is_(page) if page is None else KgClaim.page == page,
                                               KgClaim.quote.is_(quote) if quote is None else KgClaim.quote == quote))
    if existing is not None:
        return existing
    c = KgClaim(rel_id=rel.id, source_kind=source_kind, source_ref=source_ref[:2000], page=page,
                quote=(quote or None) and quote[:2000], confidence=max(0.0, min(1.0, confidence)), status=status,
                extractor_version=extractor_version, extracted_at=get_clock().now(),
                reviewed_by="exchange" if status == "verified" else None,
                reviewed_at=get_clock().now() if status == "verified" else None)
    db.add(c)
    db.flush()
    refresh_relationship(db, rel)
    return c


def refresh_relationship(db: Session, rel: KgRelationship) -> None:
    claims = db.scalars(select(KgClaim).where(KgClaim.rel_id == rel.id, KgClaim.status != "rejected")).all()
    rel.verified = any(c.status == "verified" for c in claims)
    rel.confidence = max((c.confidence for c in claims), default=0.0)
    rel.updated_at = get_clock().now()


def review_claim(db: Session, claim_id: int, decision: str, actor: str, mode: str) -> KgClaim:
    if decision not in ("verified", "rejected", "pending"):
        raise GraphError("decision must be verified, rejected or pending")
    c = db.get(KgClaim, claim_id)
    if c is None:
        raise GraphError("claim not found")
    before = c.status
    c.status, c.reviewed_by, c.reviewed_at = decision, actor, get_clock().now()
    rel = db.get(KgRelationship, c.rel_id)
    if rel is not None:
        refresh_relationship(db, rel)
    audit.append(db, actor=actor, action="kg_claim_reviewed", entity="kg_claims", entity_id=str(claim_id), mode=mode,
                 before={"status": before}, after={"status": decision})
    return c


# ------------------------------------------------------------------ manual claims import (CSV)


def _company(db: Session, symbol: str) -> KgEntity:
    sym = symbol.strip().upper()
    inst = db.scalar(select(Instrument).where(Instrument.exchange == "NSE", Instrument.segment == "NSE",
                                              Instrument.tradingsymbol == sym))
    if inst is None:
        raise GraphError(f"{sym} is not an NSE equity in the instrument master")
    return entity(db, "company", sym, inst.name or sym, inst.instrument_token)


def import_claims_csv(db: Session, data: bytes, actor: str, mode: str) -> dict[str, Any]:
    """Columns: from_symbol, rel_type, to_type, to_key, [to_name, weight, unit, source_url, page, quote, confidence].
    Every row becomes a *pending* claim; nothing counts until you verify it in the Knowledge Graph screen."""
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    done, errors = 0, []
    for i, r in enumerate(rows):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        try:
            src = _company(db, r.get("from_symbol", ""))
            rel_type = r.get("rel_type", "").upper()
            to_type = r.get("to_type", "").lower()
            if to_type == "company":
                dst = _company(db, r.get("to_key", ""))
            else:
                if not r.get("to_key"):
                    raise GraphError("to_key is required")
                dst = entity(db, to_type, r["to_key"], r.get("to_name") or r["to_key"])
            if not r.get("source_url"):
                raise GraphError("source_url is required (where the fact is disclosed)")
            weight = float(r["weight"]) if r.get("weight") else None
            rel = relationship(db, src, dst, rel_type, "manual", weight=weight, unit=r.get("unit") or None)
            add_claim(db, rel, "manual", r["source_url"], float(r.get("confidence") or 0.8),
                      page=int(r["page"]) if r.get("page") else None, quote=r.get("quote") or None)
            done += 1
        except (GraphError, ValueError) as e:
            errors.append(f"row {i + 2}: {e}")
    audit.append(db, actor=actor, action="kg_claims_imported", entity="kg_claims", entity_id=None, mode=mode,
                 after={"rows": len(rows), "imported": done, "errors": len(errors)})
    return {"rows": len(rows), "imported": done, "errors": errors[:50]}


def search(db: Session, q: str, limit: int = 20) -> list[KgEntity]:
    like = f"%{q.strip()}%"
    return list(db.scalars(select(KgEntity).where(or_(KgEntity.key.ilike(like), KgEntity.name.ilike(like)))
                           .order_by(KgEntity.type, KgEntity.key).limit(limit)))
