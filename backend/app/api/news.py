"""News clusters, sources, LLM usage, eval labels and results (Phase 10)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select

from app.agents import classifier, llm
from app.agents.evals import runner as evals
from app.api.deps import DbDep, SettingsDep, UserDep
from app.core.clock import get_clock
from app.core.logging import get_logger
from app.db.models import (
    Document,
    DocumentEntity,
    EvalLabel,
    EventClassification,
    LlmCall,
    NewsCluster,
    NewsFetchRun,
)
from app.news import jobs as news_jobs
from app.news.sources import load_sources

router = APIRouter(tags=["news"])
log = get_logger("api.news")


def _fetch_now() -> None:
    try:
        news_jobs.fetch_all()
        news_jobs.classify_pending()
    except Exception as e:  # background task: log, never crash the API
        log.error("news.manual_fetch_failed", error=str(e)[:300])


def get_fetcher() -> Callable[[], None]:
    return _fetch_now


FetcherDep = Annotated[Callable[[], None], Depends(get_fetcher)]


class LabelIn(BaseModel):
    event_type: str
    direction: str = Field(pattern="^(positive|negative|mixed|neutral)$")
    entities: list[str] = Field(default_factory=list, max_length=30)
    note: str | None = Field(None, max_length=500)


def _latest_classifications(db: DbDep, ids: list[int]) -> dict[int, EventClassification]:
    out: dict[int, EventClassification] = {}
    if ids:
        for c in db.scalars(select(EventClassification).where(EventClassification.cluster_id.in_(ids))
                            .order_by(EventClassification.created_at)):
            out[c.cluster_id] = c
    return out


def _cls_out(c: EventClassification | None) -> dict[str, Any] | None:
    if c is None:
        return None
    return {"event_type": c.event_type, "sentiment": c.sentiment, "novelty": c.novelty, "scope": c.scope,
            "duration": c.duration, "confidence": c.confidence, "injection_suspected": c.injection_suspected,
            "entities": c.entities, "dropped": c.dropped, "credibility_note": c.credibility_note, "model": c.model,
            "prompt_version": c.prompt_version, "created_at": c.created_at}


@router.get("/news/clusters")
def clusters(db: DbDep, _: UserDep, hours: int = Query(48, ge=1, le=24 * 30), symbol: str | None = None,
             event_type: str | None = None, verified: bool = False, relevant: bool = True,
             limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    since = get_clock().now() - timedelta(hours=hours)
    q = select(NewsCluster).where(NewsCluster.last_published_at >= since)
    if relevant:
        q = q.where(NewsCluster.relevant.is_(True))
    if verified:
        q = q.where(NewsCluster.verification == "CONFIRMED")
    if symbol:
        q = q.where(NewsCluster.id.in_(select(DocumentEntity.cluster_id).where(
            DocumentEntity.kind == "company", DocumentEntity.ref == symbol.upper())))
    rows = db.scalars(q.order_by(NewsCluster.last_published_at.desc()).limit(limit * 3 if event_type else limit)).all()
    ids = [c.id for c in rows]
    cls = _latest_classifications(db, ids)
    ents: dict[int, set[tuple[str, str]]] = {}
    for cid, kind, ref in db.execute(select(DocumentEntity.cluster_id, DocumentEntity.kind, DocumentEntity.ref)
                                     .where(DocumentEntity.cluster_id.in_(ids))) if ids else []:
        ents.setdefault(cid, set()).add((kind, ref))
    flagged = set(db.scalars(select(Document.cluster_id).where(
        Document.cluster_id.in_(ids), func.jsonb_array_length(Document.injection_flags) > 0))) if ids else set()
    labelled = set(db.scalars(select(EvalLabel.cluster_id).where(EvalLabel.cluster_id.in_(ids)))) if ids else set()
    out = []
    for c in rows:
        k = cls.get(c.id)
        if event_type and (k is None or k.event_type != event_type):
            continue
        out.append({"id": c.id, "headline": c.headline, "first_published_at": c.first_published_at,
                    "last_published_at": c.last_published_at, "size": c.size, "sources": len(c.domains or {}),
                    "top_credibility": c.top_credibility, "verification": c.verification, "status": c.status,
                    "entities": sorted(f"{a}:{b}" for a, b in ents.get(c.id, set())),
                    "injection_flagged": c.id in flagged or bool(k and k.injection_suspected),
                    "classification": _cls_out(k), "labelled": c.id in labelled})
        if len(out) >= limit:
            break
    return {"clusters": out, "hours": hours,
            "total_recent": db.scalar(select(func.count()).select_from(NewsCluster)
                                      .where(NewsCluster.last_published_at >= since)) or 0}


@router.get("/news/clusters/{cluster_id}")
def cluster_detail(cluster_id: int, db: DbDep, _: UserDep) -> dict[str, Any]:
    c = db.get(NewsCluster, cluster_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "cluster not found")
    docs = db.scalars(select(Document).where(Document.cluster_id == cluster_id).order_by(Document.published_at)).all()
    ents = db.scalars(select(DocumentEntity).where(DocumentEntity.cluster_id == cluster_id)).all()
    hist = db.scalars(select(EventClassification).where(EventClassification.cluster_id == cluster_id)
                      .order_by(EventClassification.created_at.desc())).all()
    label = db.scalar(select(EvalLabel).where(EvalLabel.cluster_id == cluster_id)
                      .order_by(EvalLabel.labelled_at.desc()).limit(1))
    return {
        "id": c.id, "headline": c.headline, "verification": c.verification, "top_credibility": c.top_credibility,
        "domains": c.domains, "status": c.status, "first_published_at": c.first_published_at,
        "documents": [{"id": d.id, "source_id": d.source_id, "domain": d.domain, "url": d.url, "title": d.title,
                       "summary": d.summary, "published_at": d.published_at, "estimated": d.published_estimated,
                       "credibility": d.credibility, "injection_flags": d.injection_flags} for d in docs],
        "entities": [{"kind": e.kind, "ref": e.ref, "mention": e.mention, "method": e.method, "score": e.score}
                     for e in ents],
        "classifications": [_cls_out(h) for h in hist],
        "label": None if label is None else {"event_type": label.event_type, "direction": label.direction,
                                             "entities": label.entities, "note": label.note,
                                             "labelled_at": label.labelled_at},
    }


@router.post("/news/clusters/{cluster_id}/label", status_code=status.HTTP_201_CREATED)
def label_cluster(cluster_id: int, body: LabelIn, db: DbDep, user: UserDep) -> dict[str, Any]:
    if db.get(NewsCluster, cluster_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "cluster not found")
    _, types = classifier.taxonomy()
    if body.event_type not in types:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "event_type must be one of the taxonomy keys")
    db.add(EvalLabel(cluster_id=cluster_id, event_type=body.event_type, direction=body.direction,
                     entities=sorted({e.upper() for e in body.entities}), note=body.note, labelled_by=user.username,
                     labelled_at=get_clock().now()))
    db.flush()
    return {"cluster_id": cluster_id, "labelled": True,
            "labelled_total": db.scalar(select(func.count(func.distinct(EvalLabel.cluster_id)))) or 0}


@router.get("/news/taxonomy")
def taxonomy(_: UserDep) -> dict[str, Any]:
    version, types = classifier.taxonomy()
    return {"version": version, "types": types}


@router.get("/news/sources")
def sources(db: DbDep, _: UserDep) -> list[dict[str, Any]]:
    cfg = load_sources()
    entries = [{"id": s["id"], "name": s["name"], "kind": "rss", "enabled": bool(s.get("enabled")),
                "credibility": s.get("credibility"), "note": s.get("note")} for s in cfg.get("rss") or []]
    g = cfg.get("gdelt") or {}
    entries += [{"id": f"gdelt_{i}", "name": f"GDELT: {q}", "kind": "gdelt", "enabled": bool(g.get("enabled")),
                 "credibility": "per domain", "note": "free incl. commercial use; citation required"}
                for i, q in enumerate(g.get("queries") or [])]
    last = {r.source_id: r for r in db.scalars(select(NewsFetchRun).where(
        NewsFetchRun.id.in_(select(func.max(NewsFetchRun.id)).group_by(NewsFetchRun.source_id))))}
    docs = dict(db.execute(select(Document.source_id, func.count()).group_by(Document.source_id)).all())
    for e in entries:
        r = last.get(e["id"])
        e["last_run"] = None if r is None else {"at": r.started_at, "status": r.status, "fetched": r.fetched,
                                                "inserted": r.inserted, "error": r.error}
        e["documents"] = docs.get(e["id"], 0)
    return entries


@router.post("/news/fetch", status_code=status.HTTP_202_ACCEPTED)
def fetch_now(_: UserDep, bg: BackgroundTasks, fetcher: FetcherDep) -> dict[str, str]:
    bg.add_task(fetcher)
    return {"status": "queued"}


@router.get("/llm/status")
def llm_status(db: DbDep, settings: SettingsDep, _: UserDep) -> dict[str, Any]:
    now = get_clock().now()
    start = llm._day_start(now)
    per_agent = {a: {"cost_inr": float(c or 0), "calls": n} for a, c, n in db.execute(
        select(LlmCall.agent, func.sum(LlmCall.cost_inr), func.count()).where(LlmCall.created_at >= start)
        .group_by(LlmCall.agent))}
    by_status = dict(db.execute(select(LlmCall.status, func.count()).where(LlmCall.created_at >= start)
                                .group_by(LlmCall.status)).all())
    recent = db.scalars(select(LlmCall).order_by(LlmCall.id.desc()).limit(15)).all()
    pending = db.scalar(select(func.count()).select_from(NewsCluster).where(
        and_(NewsCluster.relevant.is_(True), NewsCluster.status == "new"))) or 0
    spent = llm.spent_today(db)
    return {
        "configured": settings.llm_configured, "model": settings.llm_classifier_model,
        "daily_cap_inr": settings.llm_daily_cap_inr, "soft_cap_pct": settings.llm_soft_cap_pct,
        "agent_caps_inr": settings.llm_agent_caps_inr, "spent_today_inr": round(spent, 4),
        "per_agent": per_agent, "by_status": by_status, "pending_clusters": pending,
        "recent": [{"at": c.created_at, "agent": c.agent, "model": c.model, "status": c.status,
                    "input_tokens": c.input_tokens, "output_tokens": c.output_tokens, "cost_inr": float(c.cost_inr),
                    "error": c.error} for c in recent],
        "note": None if settings.llm_configured else
        "No Anthropic key: news is fetched, de-duplicated, clustered and tagged deterministically; AI classification "
        "is off and shown as unavailable. Add NEXUS_ANTHROPIC_API_KEY to .env to enable it.",
    }


@router.get("/evals/latest")
def evals_latest(_: UserDep) -> dict[str, Any]:
    return evals.latest() or {"note": "no evaluation run yet (python -m app.cli run-evals)"}
