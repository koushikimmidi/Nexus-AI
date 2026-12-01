"""Knowledge graph, §8.5 queries, transmission rules, event studies, market events and impacts (Phase 11)."""

from __future__ import annotations

import base64
import binascii
from collections.abc import Callable
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.agents import extractor, llm
from app.api.deps import DbDep, UserDep
from app.core.clock import get_clock
from app.core.logging import get_logger
from app.core.mode import current_mode
from app.db.models import (
    EventImpact,
    EventStudyResult,
    Instrument,
    KgClaim,
    KgEntity,
    KgRelationship,
    MarketEvent,
    RulePerformance,
    TransmissionRule,
)
from app.events import impact
from app.events import jobs as event_jobs
from app.events import studies as es
from app.graph import build, queries, store

router = APIRouter(tags=["graph"])
log = get_logger("api.graph")


def _b64(s: str) -> bytes:
    try:
        return base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "content_b64 is not valid base64") from None


def _refresh() -> None:
    try:
        event_jobs.refresh_impacts()
    except Exception as e:  # background task: log, never crash the API
        log.error("events.refresh_failed", error=str(e)[:300])


def _studies() -> None:
    try:
        event_jobs.nightly()
        event_jobs.weekly_studies()
    except Exception as e:
        log.error("events.studies_failed", error=str(e)[:300])


def get_jobs() -> dict[str, Callable[[], None]]:
    return {"refresh": _refresh, "studies": _studies}


JobsDep = Annotated[dict[str, Callable[[], None]], Depends(get_jobs)]


class ReviewIn(BaseModel):
    decision: str = Field(pattern="^(verified|rejected|pending)$")


class FileIn(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    content_b64: str = Field(min_length=1)


class ExtractIn(FileIn):
    symbol: str = Field(min_length=1, max_length=64)


# ---------------------------------------------------------------- graph


@router.get("/graph/summary")
def graph_summary(db: DbDep, _: UserDep) -> dict[str, Any]:
    return build.summary(db)


@router.get("/graph/search")
def graph_search(db: DbDep, _: UserDep, q: str = Query(min_length=1, max_length=100)) -> list[dict[str, Any]]:
    return [{"id": e.id, "type": e.type, "key": e.key, "name": e.name} for e in store.search(db, q)]


@router.get("/graph/entities/{entity_id}")
def graph_entity(entity_id: int, db: DbDep, _: UserDep) -> dict[str, Any]:
    e = db.get(KgEntity, entity_id)
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "entity not found")
    rels = db.scalars(select(KgRelationship).where((KgRelationship.from_id == e.id) | (KgRelationship.to_id == e.id))
                      .order_by(KgRelationship.type).limit(500)).all()
    others = {x.id: x for x in db.scalars(select(KgEntity).where(KgEntity.id.in_(
        {r.to_id if r.from_id == e.id else r.from_id for r in rels})))} if rels else {}
    claims = queries._claims(db, [r.id for r in rels])
    out_rels = []
    for r in rels:
        o = others.get(r.to_id if r.from_id == e.id else r.from_id)
        out_rels.append({"id": r.id, "direction": "out" if r.from_id == e.id else "in", "type": r.type,
                         "other": None if o is None else {"id": o.id, "type": o.type, "key": o.key, "name": o.name},
                         "weight": r.weight, "unit": r.unit, "verified": r.verified, "confidence": r.confidence,
                         "source_kind": r.source_kind, "valid_from": r.valid_from, "valid_to": r.valid_to,
                         "claims": claims.get(r.id, [])})
    sens = []
    if e.instrument_token:
        from app.events import factors as fx

        for f in [*fx.config()["factors"], "sector"]:
            s = fx.latest(db, f, [e.instrument_token]).get(e.instrument_token)
            if s:
                sens.append({"factor": f, "beta": s.beta, "se": s.se, "n": s.n, "r2": s.r2, "as_of": s.as_of})
    return {"id": e.id, "type": e.type, "key": e.key, "name": e.name, "aliases": e.aliases,
            "instrument_token": e.instrument_token, "relationships": out_rels, "sensitivities": sens}


@router.get("/graph/claims/pending")
def pending_claims(db: DbDep, _: UserDep, limit: int = Query(100, ge=1, le=500)) -> list[dict[str, Any]]:
    rows = db.execute(select(KgClaim, KgRelationship).join(KgRelationship, KgRelationship.id == KgClaim.rel_id)
                      .where(KgClaim.status == "pending").order_by(KgClaim.extracted_at.desc()).limit(limit)).all()
    ents = {x.id: x for x in db.scalars(select(KgEntity).where(KgEntity.id.in_(
        {r.from_id for _, r in rows} | {r.to_id for _, r in rows})))} if rows else {}
    return [{"claim_id": c.id, "rel_type": r.type, "from": ents[r.from_id].key if r.from_id in ents else None,
             "to": f"{ents[r.to_id].type}:{ents[r.to_id].name}" if r.to_id in ents else None, "weight": r.weight,
             "unit": r.unit, "source": c.source_ref, "page": c.page, "quote": c.quote, "confidence": c.confidence,
             "source_kind": c.source_kind} for c, r in rows]


@router.post("/graph/claims/{claim_id}/review")
def review(claim_id: int, body: ReviewIn, db: DbDep, user: UserDep) -> dict[str, Any]:
    try:
        c = store.review_claim(db, claim_id, body.decision, user.username, current_mode(db).value)
    except store.GraphError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND if "not found" in str(e) else 422, str(e)) from None
    return {"claim_id": c.id, "status": c.status}


@router.post("/graph/claims/import")
def import_claims(body: FileIn, db: DbDep, user: UserDep) -> dict[str, Any]:
    try:
        return store.import_claims_csv(db, _b64(body.content_b64), user.username, current_mode(db).value)
    except UnicodeDecodeError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "file is not UTF-8 CSV") from None


@router.post("/graph/extract")
def extract(body: ExtractIn, db: DbDep, user: UserDep) -> dict[str, Any]:
    try:
        return extractor.extract(db, body.symbol, body.file_name, _b64(body.content_b64), user.username)
    except (extractor.ExtractionError, store.GraphError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from None
    except llm.LlmUnavailable as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"AI extraction unavailable: {e}") from None


@router.post("/graph/sync", status_code=status.HTTP_202_ACCEPTED)
def graph_sync(_: UserDep, bg: BackgroundTasks, jobs: JobsDep) -> dict[str, str]:
    bg.add_task(jobs["studies"])
    return {"status": "queued (graph structure, sensitivities, event studies)"}


# ---------------------------------------------------------------- §8.5 queries


@router.get("/graph/query/factor-shock")
def q_factor(db: DbDep, _: UserDep, factor: str = "brent", move_pct: float = 6.0) -> dict[str, Any]:
    try:
        return queries.factor_shock(db, factor, move_pct)
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from None


@router.get("/graph/query/owner")
def q_owner(db: DbDep, _: UserDep, q: str = Query(min_length=2, max_length=100)) -> dict[str, Any]:
    return queries.owner(db, q)


@router.get("/graph/query/exposed")
def q_exposed(db: DbDep, _: UserDep, rel: str = "REVENUE_EXPOSURE", to_type: str = "country", to: str = "usa",
              industry: str | None = None) -> dict[str, Any]:
    return queries.exposed(db, rel.upper(), to_type, store.norm_key(to) if to_type not in ("company",) else to,
                           industry)


@router.get("/graph/query/shared-exposure")
def q_shared(db: DbDep, _: UserDep, symbols: str | None = None) -> dict[str, Any]:
    return queries.shared_exposure(db, [s for s in (symbols or "").split(",") if s.strip()] or None)


# ---------------------------------------------------------------- rules, studies, events, impacts


@router.get("/events/rules")
def rules(db: DbDep, _: UserDep) -> list[dict[str, Any]]:
    latest: dict[str, list[EventStudyResult]] = {}
    last_id = db.scalar(select(EventStudyResult.study_id).order_by(EventStudyResult.computed_at.desc()).limit(1))
    if last_id:
        for r in db.scalars(select(EventStudyResult).where(EventStudyResult.study_id == last_id)):
            latest.setdefault(r.rule_id or "", []).append(r)
    perf: dict[str, RulePerformance] = {}
    for p in db.scalars(select(RulePerformance).order_by(RulePerformance.computed_at)):
        perf[p.rule_id] = p
    out = []
    for t in es.rules_table(db):
        studies = sorted(latest.get(t.rule_id, []), key=lambda r: (r.group_key, r.window))
        out.append({"rule_id": t.rule_id, "version": t.version, "trigger": t.trigger, "affected": t.affected,
                    "horizon_days": t.horizon_days, "rationale": t.rationale, "status": t.status,
                    "status_reason": t.status_reason, "status_at": t.status_at,
                    "studies": [{"group": r.group_key, "window": r.window, "n": r.n, "mean": r.mean, "median": r.median,
                                 "hit_rate": r.hit_rate, "std": r.std, "p_raw": r.p_raw, "p_adj": r.p_adj,
                                 "from": r.date_from, "to": r.date_to, "breakdown": r.regime_breakdown}
                                for r in studies],
                    "study_id": last_id})
    return out


@router.get("/events/assessments")
def assessments(db: DbDep, _: UserDep, days: int = Query(7, ge=1, le=90), symbol: str | None = None,
                kind: str | None = None, limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    since = get_clock().now() - timedelta(days=days)
    q = select(MarketEvent).where(MarketEvent.first_published_at >= since)
    if kind:
        q = q.where(MarketEvent.kind == kind)
    if symbol:
        q = q.where(MarketEvent.id.in_(select(EventImpact.event_id).where(EventImpact.symbol == symbol.upper())))
    events = db.scalars(q.order_by(MarketEvent.first_published_at.desc()).limit(limit)).all()
    ids = [e.id for e in events]
    imps: dict[int, list[EventImpact]] = {}
    for i in db.scalars(select(EventImpact).where(EventImpact.event_id.in_(ids))) if ids else []:
        imps.setdefault(i.event_id, []).append(i)
    order = {"high": 0, "medium": 1, "low": 2}
    return {"events": [{
        "event_id": e.id, "kind": e.kind, "event_type": e.event_type, "headline": e.headline,
        "first_published_at": e.first_published_at, "detected_at": e.detected_at, "verification": e.verification,
        "scope": e.scope, "payload": e.payload, "model_versions": e.model_versions,
        "affected": [{"symbol": i.symbol, "order": i.order, "relationship_path": i.relationship_path,
                      "expected_direction": i.expected_direction,
                      "expected_move_range_pct": None if i.move_lo is None else
                      [round(i.move_lo * 100, 2), round((i.move_hi or 0) * 100, 2)],
                      "horizon_days": i.horizon_days, "evidence": i.evidence, "priced_in_status": i.priced_in_status,
                      "abnormal_return_since_event_pct": None if i.abnormal_return is None else
                      round(i.abnormal_return * 100, 2), "confidence": i.confidence, "rule_id": i.rule_id,
                      "rule_status": i.rule_status}
                     for i in sorted(imps.get(e.id, []), key=lambda i: (order.get(i.confidence, 3), i.order,
                                                                         i.symbol))],
        "missing_data": [m for m, cond in [
            ("no sensitivities or validated event study: expected move range unknown",
             any(i.move_lo is None for i in imps.get(e.id, []))),
            ("unverified event: contributes 0 to scores", e.verification != "CONFIRMED")] if cond],
    } for e in events], "days": days}


@router.get("/events/c4/{symbol}")
def c4(symbol: str, db: DbDep, _: UserDep) -> dict[str, Any]:
    tok = db.scalar(select(Instrument.instrument_token).where(Instrument.exchange == "NSE",
                                                              Instrument.tradingsymbol == symbol.upper()))
    if tok is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "symbol not found")
    score, parts = impact.c4(db, tok)
    return {"symbol": symbol.upper(), "c4": score, "contributions": parts,
            "formula": "C4 = 50 + 25·clip(Σ dir·conf·status_w·fresh, −2, 2) over events in the last 5 days"}


@router.post("/events/refresh", status_code=status.HTTP_202_ACCEPTED)
def refresh(_: UserDep, bg: BackgroundTasks, jobs: JobsDep) -> dict[str, str]:
    bg.add_task(jobs["refresh"])
    return {"status": "queued"}


@router.get("/events/stats")
def stats(db: DbDep, _: UserDep) -> dict[str, Any]:
    return {"events": dict(db.execute(select(MarketEvent.kind, func.count()).group_by(MarketEvent.kind)).all()),
            "impacts": db.scalar(select(func.count()).select_from(EventImpact)) or 0,
            "rules_by_status": dict(db.execute(select(TransmissionRule.status, func.count())
                                               .group_by(TransmissionRule.status)).all())}
