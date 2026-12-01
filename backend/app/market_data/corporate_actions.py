"""Corporate actions: detection (candidates only), confirmation, and point-in-time price adjustment.

* Raw candles are never modified. Adjusted series are computed on read.
* ``price_factor`` = post-ex price / pre-ex price (a 1:2 split → 0.5). Pre-ex prices are multiplied by it and
  volumes divided by it.
* Only **confirmed** actions are applied, and only when ``published_at <= as_of`` (spec §2.7). For a detected action
  ``published_at`` defaults to 09:15 IST on the ex-date: the price change is public at the open, and the action itself
  was announced earlier. You may set an earlier announcement date when confirming.
* Whether Kite's historical candles are already adjusted is UNVERIFIED. Until ``kite_candles_adjusted`` is set to
  ``"no"``, ``adjusted_bars`` refuses to adjust (double adjustment would corrupt prices). Detection still runs: if
  known splits show no price jump in Kite data, that itself shows Kite adjusts.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from decimal import Decimal
from itertools import pairwise
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.core.clock import IST, get_clock
from app.data_quality.checks import DailyBar, match_standard_factor
from app.db.models import CorporateAction


class AdjustmentUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class ActionCandidate:
    ex_date: date
    action_type: str
    price_factor: float
    label: str
    evidence: dict[str, Any]


@dataclass(frozen=True)
class AppliedAction:
    ex_date: date
    price_factor: float
    published_at: datetime


def detect(bars: Sequence[DailyBar], low: float = 0.7, high: float = 1.5, tol: float = 0.03) -> list[ActionCandidate]:
    out = []
    for prev, cur in pairwise(bars):
        gap = cur.open / prev.close
        move = cur.close / prev.close
        ratio = gap if not (low <= gap <= high) else move
        if low <= ratio <= high:
            continue
        m = match_standard_factor(gap, tol) or match_standard_factor(move, tol)
        if not m:
            continue
        label, kind, factor = m
        vol_ratio = (cur.volume / prev.volume) if prev.volume else None
        out.append(ActionCandidate(cur.date, kind, factor, label, {
            "prev_close": prev.close, "open": cur.open, "close": cur.close, "gap_ratio": round(gap, 6),
            "close_ratio": round(move, 6), "volume_ratio": round(vol_ratio, 3) if vol_ratio else None,
        }))
    return out


def default_published_at(ex_date: date) -> datetime:
    return datetime.combine(ex_date, time(9, 15), IST)


def adjust(bars: Sequence[DailyBar], actions: Sequence[AppliedAction], as_of: datetime) -> list[DailyBar]:
    """Pure PIT back-adjustment. Actions not yet published at ``as_of`` are ignored."""
    known = [a for a in actions if a.published_at <= as_of]
    out = []
    for b in bars:
        m = 1.0
        for a in known:
            if a.ex_date > b.date:
                m *= a.price_factor
        if m == 1.0:
            out.append(b)
        else:
            out.append(replace(b, open=b.open * m, high=b.high * m, low=b.low * m, close=b.close * m,
                               volume=round(b.volume / m)))
    return out


# ---------------------------------------------------------------- persistence


def store_candidates(db: Session, instrument_token: int, cands: Sequence[ActionCandidate]) -> int:
    n = 0
    for c in cands:
        stmt = insert(CorporateAction).values(
            instrument_token=instrument_token, ex_date=c.ex_date, action_type=c.action_type,
            price_factor=Decimal(str(round(c.price_factor, 10))), ratio_label=c.label, source="detected",
            status="candidate", evidence=c.evidence, published_at=default_published_at(c.ex_date),
        ).on_conflict_do_nothing(index_elements=["instrument_token", "ex_date", "source"]).returning(CorporateAction.id)
        n += len(db.execute(stmt).all())  # rowcount is unreliable (-1) for INSERT .. ON CONFLICT with psycopg
    return n


def decide(db: Session, action_id: int, confirm: bool, actor: str, mode: str,
           announced_on: date | None = None) -> CorporateAction:
    ca = db.get(CorporateAction, action_id)
    if ca is None:
        raise LookupError(f"corporate action {action_id} not found")
    if ca.status != "candidate":
        raise ValueError(f"already {ca.status}")
    before = {"status": ca.status, "published_at": ca.published_at.isoformat()}
    ca.status = "confirmed" if confirm else "rejected"
    ca.decided_by, ca.decided_at = actor, get_clock().now()
    if confirm and announced_on is not None:
        if announced_on > ca.ex_date:
            raise ValueError("announcement date cannot be after the ex-date")
        ca.published_at = datetime.combine(announced_on, time(15, 30), IST)  # conservative: end of announcement day
    audit.append(db, actor=actor, action=f"corporate_action_{ca.status}", entity="corporate_action",
                 entity_id=str(ca.id), mode=mode, before=before,
                 after={"status": ca.status, "published_at": ca.published_at.isoformat(),
                        "factor": str(ca.price_factor), "ex_date": ca.ex_date.isoformat()})
    return ca


def confirmed_actions(db: Session, instrument_token: int) -> list[AppliedAction]:
    rows = db.scalars(select(CorporateAction).where(
        CorporateAction.instrument_token == instrument_token, CorporateAction.status == "confirmed"))
    return [AppliedAction(r.ex_date, float(r.price_factor), r.published_at) for r in rows]


def adjusted_bars(db: Session, instrument_token: int, bars: Sequence[DailyBar], as_of: datetime,
                  kite_candles_adjusted: str) -> list[DailyBar]:
    if kite_candles_adjusted != "no":
        raise AdjustmentUnavailable(
            "Kite candle adjustment status is "
            f"'{kite_candles_adjusted}'; set NEXUS_KITE_CANDLES_ADJUSTED=no once verified, or use raw bars"
        )
    return adjust(bars, confirmed_actions(db, instrument_token), as_of)
