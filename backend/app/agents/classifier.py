"""News Intelligence agent: classify a news cluster with Claude, then validate deterministically (spec §9.1 step 6).

Defences (AGENTS.md): untrusted text is neutralised and wrapped in labelled blocks; the model has no tools and must
return schema-constrained JSON; entity mentions must appear verbatim in the cited report or they are dropped;
mentions are resolved to symbols by the deterministic resolver, never by the model; results are cached by content
hash so identical content is never analysed twice.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import llm
from app.core.clock import get_clock
from app.core.config import get_settings
from app.db.models import Document, DocumentEntity, EventClassification, NewsCluster
from app.news.entities import Resolver
from app.news.sources import CONFIG_DIR
from app.news.text import neutralise

AGENT = "news_classifier"
CLASSIFIER_VERSION = "cls-1.0"
PROMPT_VERSION = "news_classifier_v1"
PROMPT_DIR = Path(__file__).parent / "prompts"
MAX_DOCS = 6
SENTIMENTS = ["positive", "negative", "mixed", "neutral"]
NOVELTY = ["new", "update", "known"]
SCOPES = ["company", "sector", "market", "global"]
DURATIONS = ["transient", "medium", "structural"]
ENTITY_TYPES = ["company", "commodity", "country", "regulator", "sector"]


@lru_cache
def taxonomy() -> tuple[str, dict[str, str]]:
    raw = yaml.safe_load((CONFIG_DIR / "taxonomy.yaml").read_text(encoding="utf-8"))
    return str(raw["version"]), dict(raw["types"])


@lru_cache
def system_prompt() -> str:
    _, types = taxonomy()
    body = (PROMPT_DIR / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")
    return body.replace("{taxonomy}", "\n".join(f"- `{k}`: {v}" for k, v in types.items()))


def output_schema() -> dict[str, Any]:
    _, types = taxonomy()
    return {
        "type": "object",
        "properties": {
            "event_type": {"type": "string", "enum": list(types)},
            "sentiment": {"type": "string", "enum": SENTIMENTS},
            "novelty": {"type": "string", "enum": NOVELTY},
            "scope": {"type": "string", "enum": SCOPES},
            "expected_duration": {"type": "string", "enum": DURATIONS},
            "entities": {"type": "array", "items": {
                "type": "object",
                "properties": {"mention": {"type": "string"}, "type": {"type": "string", "enum": ENTITY_TYPES},
                               "source_ref": {"type": "string"}},
                "required": ["mention", "type", "source_ref"], "additionalProperties": False}},
            "credibility_note": {"type": "string"},
            "confidence": {"type": "number"},
            "injection_suspected": {"type": "boolean"},
        },
        "required": ["event_type", "sentiment", "novelty", "scope", "expected_duration", "entities",
                     "credibility_note", "confidence", "injection_suspected"],
        "additionalProperties": False,
    }


def render_user(cluster: NewsCluster, docs: list[Document], known: list[DocumentEntity]) -> str:
    """Trusted context first (verification, credibility, resolver output), then each report as untrusted data."""
    lines = [f"Cluster {cluster.id}: {cluster.size} report(s) from {len(cluster.domains or {})} source(s); "
             f"verification {cluster.verification}; most credible source tier: {cluster.top_credibility}.",
             "Entities found by the deterministic resolver: "
             + (", ".join(sorted({f"{e.kind}:{e.ref}" for e in known})) or "none") + ".", ""]
    for d in docs:
        lines.append(f"Report doc:{d.id} · source tier {d.credibility} · published {d.published_at.isoformat()}"
                     f"{' (estimated)' if d.published_estimated else ''}")
        lines.append(f'<untrusted_content source_id="doc:{d.id}">')
        lines.append(f"Title: {neutralise(d.title)}")
        if d.summary:
            lines.append(f"Summary: {neutralise(d.summary)}")
        lines.append("</untrusted_content>")
        lines.append("")
    lines.append("Classify this cluster.")
    return "\n".join(lines)


def validate(data: dict[str, Any], docs: list[Document],
             resolver: Resolver) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Keep only entities whose mention appears verbatim in the cited report; resolve them deterministically."""
    _, types = taxonomy()
    if data.get("event_type") not in types:
        raise llm.LlmUnavailable(f"event_type {data.get('event_type')!r} not in taxonomy", "schema_error")
    texts = {f"doc:{d.id}": f"{d.title}\n{d.summary or ''}".lower() for d in docs}
    kept, dropped = [], []
    for e in data.get("entities") or []:
        mention, ref = str(e.get("mention", "")).strip(), str(e.get("source_ref", ""))
        if not mention or ref not in texts or mention.lower() not in texts[ref]:
            dropped.append({**e, "reason": "mention not found verbatim in the cited report"})
            continue
        m = resolver.lookup_mention(mention)
        kept.append({**e, "resolved_kind": m.kind if m else None, "resolved_ref": m.ref if m else None})
    conf = data.get("confidence")
    data["confidence"] = min(1.0, max(0.0, float(conf))) if isinstance(conf, int | float) else 0.0
    data["entities"] = kept
    return data, dropped


def classify_cluster(db: Session, cluster: NewsCluster, resolver: Resolver, api: Any = None) -> EventClassification:
    docs = list(db.scalars(select(Document).where(Document.cluster_id == cluster.id)
                           .order_by(Document.published_at).limit(MAX_DOCS)))
    known = list(db.scalars(select(DocumentEntity).where(DocumentEntity.cluster_id == cluster.id)))
    user = render_user(cluster, docs, known)
    tax_version, _ = taxonomy()
    model = get_settings().llm_classifier_model
    chash = llm.content_hash(PROMPT_VERSION, model, tax_version, user)
    cached = db.scalar(select(EventClassification).where(EventClassification.content_hash == chash).limit(1))
    if cached is not None:
        if cached.cluster_id == cluster.id:
            return cached
        prev = {"event_type": cached.event_type, "sentiment": cached.sentiment, "novelty": cached.novelty,
                "scope": cached.scope, "expected_duration": cached.duration, "confidence": cached.confidence,
                "injection_suspected": cached.injection_suspected, "entities": cached.entities,
                "credibility_note": cached.credibility_note}
        row = _row(cluster.id, chash, model, tax_version, prev, cached.dropped, cached.llm_call_id)
        db.add(row)
        db.flush()
        return row
    res = llm.call_json(db, agent=AGENT, prompt_version=PROMPT_VERSION, system=system_prompt(), user=user,
                        schema=output_schema(), max_tokens=2048, critical=True, chash=chash, api=api)
    data, dropped = validate(res.data, docs, resolver)
    pre_flagged = any(d.injection_flags for d in docs)
    data["injection_suspected"] = bool(data.get("injection_suspected")) or pre_flagged
    row = _row(cluster.id, chash, res.model, tax_version, data, dropped, res.call_id)
    db.add(row)
    db.flush()
    return row


def _row(cluster_id: int, chash: str, model: str, tax_version: str, d: dict[str, Any], dropped: list[dict[str, Any]],
         call_id: int | None) -> EventClassification:
    return EventClassification(
        cluster_id=cluster_id, content_hash=chash, classifier_version=CLASSIFIER_VERSION,
        prompt_version=PROMPT_VERSION, taxonomy_version=tax_version, model=model, event_type=d["event_type"],
        sentiment=d["sentiment"], novelty=d["novelty"], scope=d["scope"], duration=d["expected_duration"],
        confidence=float(d["confidence"]), injection_suspected=bool(d["injection_suspected"]),
        entities=d["entities"], dropped=dropped, credibility_note=(d.get("credibility_note") or "")[:500] or None,
        llm_call_id=call_id, created_at=get_clock().now())


def classify_pending(db: Session, limit: int = 40, api: Any = None) -> dict[str, int]:
    """Classify the newest relevant clusters still waiting. Stops at the first budget/outage problem."""
    out = {"classified": 0, "unavailable": 0, "skipped_reason": 0}
    if not get_settings().llm_configured and api is None:
        return out
    resolver = Resolver.from_db(db)
    pending = db.scalars(select(NewsCluster).where(NewsCluster.relevant.is_(True), NewsCluster.status == "new")
                         .order_by(NewsCluster.last_published_at.desc()).limit(limit)).all()
    for c in pending:
        try:
            classify_cluster(db, c, resolver, api)
            c.status = "classified"
            out["classified"] += 1
        except llm.LlmUnavailable as e:
            if e.status in ("budget_skipped", "not_configured", "error"):
                out["skipped_reason"] += 1
                break  # budget or outage: stop this run, try again next cycle
            c.status = "unavailable"  # refusal / invalid output for this content: don't retry it
            out["unavailable"] += 1
        c.updated_at = get_clock().now()
        db.flush()
    return out
