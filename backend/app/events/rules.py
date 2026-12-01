"""Transmission rules (spec §9.3): load the hypothesis library, keep it in the database with a status, and resolve
each rule's affected companies (industries, symbols, verified graph relationships, or the companies in the news)."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.core.config import REPO_ROOT, get_settings
from app.db.models import IndexConstituent, Instrument, KgEntity, KgRelationship, TransmissionRule

CONFIG = REPO_ROOT / "config" / "events" / "transmission_rules.yaml"


@dataclass(frozen=True)
class Member:
    token: int
    symbol: str
    via: str  # how the company was selected (industry name, "symbols", graph path, "named")


@lru_cache
def load() -> list[dict[str, Any]]:
    raw = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    rules: list[dict[str, Any]] = raw["rules"]
    ids = [r["id"] for r in rules]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate rule ids in transmission_rules.yaml")
    return rules


def sync(db: Session) -> int:
    """Insert rule versions not yet in the database (status UNVALIDATED). Existing statuses are kept."""
    n = 0
    for r in load():
        if db.get(TransmissionRule, (r["id"], str(r["version"]))) is None:
            db.add(TransmissionRule(rule_id=r["id"], version=str(r["version"]), trigger=r["trigger"],
                                    affected=r["affected"], horizon_days=int(r.get("horizon_days", 5)),
                                    rationale=r["rationale"], status="UNVALIDATED",
                                    status_reason="not yet tested by an event study", status_at=get_clock().now()))
            n += 1
    db.flush()
    return n


def current(db: Session) -> dict[str, TransmissionRule]:
    wanted = {(r["id"], str(r["version"])) for r in load()}
    return {t.rule_id: t for t in db.scalars(select(TransmissionRule)) if (t.rule_id, t.version) in wanted}


def matches_event_type(trigger: dict[str, Any], event_type: str, sentiment: str | None) -> bool:
    if trigger.get("type") != "event_type":
        return False
    if not any(fnmatch.fnmatch(event_type, p) for p in trigger.get("event_types", [])):
        return False
    want = trigger.get("sentiment")
    return want is None or want == sentiment


def matches_factor(trigger: dict[str, Any], factor: str, change: float) -> bool:
    if trigger.get("type") != "factor_move" or trigger.get("factor") != factor:
        return False
    return (change > 0) == (trigger.get("direction") == "up")


def direction(spec: str, sentiment: str | None) -> int:
    """+1 / −1, or 0 when the direction depends on news sentiment that is mixed/neutral/absent."""
    if spec == "positive":
        return 1
    if spec == "negative":
        return -1
    if spec == "with_sentiment":
        return {"positive": 1, "negative": -1}.get(sentiment or "", 0)
    return 0


def select_members(db: Session, select_spec: dict[str, Any], named: list[Member] | None = None) -> list[Member]:
    out: dict[int, Member] = {}
    if select_spec.get("named"):
        for m in named or []:
            out.setdefault(m.token, m)
    if select_spec.get("industries"):
        index = get_settings().stream_index
        wanted = [s.lower() for s in select_spec["industries"]]
        for sym, tok, ind in db.execute(select(IndexConstituent.tradingsymbol, IndexConstituent.instrument_token,
                                               IndexConstituent.industry).where(
                IndexConstituent.index_name == index, IndexConstituent.valid_to.is_(None),
                IndexConstituent.instrument_token.is_not(None), IndexConstituent.industry.is_not(None))):
            if any(w in (ind or "").lower() for w in wanted):
                out.setdefault(int(tok or 0), Member(int(tok or 0), sym, f"industry:{ind}"))
    if select_spec.get("symbols"):
        for sym, tok in db.execute(select(Instrument.tradingsymbol, Instrument.instrument_token).where(
                Instrument.exchange == "NSE", Instrument.segment == "NSE",
                Instrument.tradingsymbol.in_([s.upper() for s in select_spec["symbols"]]))):
            out.setdefault(int(tok), Member(int(tok), sym, "symbols"))
    g = select_spec.get("graph")
    if g:
        to_type, _, to_key = str(g["to"]).partition(":")
        target = db.scalar(select(KgEntity).where(KgEntity.type == to_type, KgEntity.key == to_key))
        if target is not None:
            for comp in db.scalars(select(KgEntity).join(KgRelationship, KgRelationship.from_id == KgEntity.id).where(
                    KgRelationship.to_id == target.id, KgRelationship.type == g["rel"],
                    KgRelationship.verified.is_(True), KgRelationship.valid_to.is_(None),
                    KgEntity.instrument_token.is_not(None))):
                out.setdefault(int(comp.instrument_token or 0),
                               Member(int(comp.instrument_token or 0), comp.key, f"graph:{g['rel']}→{g['to']}"))
    return sorted(out.values(), key=lambda m: m.symbol)
