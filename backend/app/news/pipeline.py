"""Deterministic news pipeline (spec §9.1 steps 1–5): normalise → dedupe → cluster → credibility → entities.

Runs without any API key. Classification (step 6) is a separate, budgeted LLM step (app/agents/classifier.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.db.models import Document, DocumentEntity, NewsCluster
from app.news import text as tx
from app.news.entities import Match, Resolver
from app.news.sources import CREDIBILITY_ORDER, RawItem, domain_credibility

CLUSTER_WINDOW = timedelta(hours=48)
FUTURE_SLACK = timedelta(minutes=10)
RELEVANT_KINDS = {"company", "sector", "index", "regulator"}


@dataclass
class IngestResult:
    fetched: int = 0
    inserted: int = 0
    duplicates: int = 0
    new_clusters: int = 0
    joined_clusters: int = 0
    flagged: int = 0
    cluster_ids: set[int] = field(default_factory=set)


def _rank(c: str) -> int:
    return CREDIBILITY_ORDER.index(c) if c in CREDIBILITY_ORDER else 1


def verification(domains: dict[str, str]) -> str:
    """CONFIRMED: a primary source, or ≥ 2 independent domains of established standing or better. Else UNVERIFIED."""
    tiers = list(domains.values())
    if "primary" in tiers:
        return "CONFIRMED"
    strong = {d for d, t in domains.items() if _rank(t) >= _rank("established")}
    return "CONFIRMED" if len(strong) >= 2 else "UNVERIFIED"


def is_relevant(matches: list[Match], credibility: str) -> bool:
    return credibility == "primary" or any(m.kind in RELEVANT_KINDS for m in matches) or \
        sum(1 for m in matches if m.kind in ("commodity", "country")) >= 2


def ingest(db: Session, items: list[RawItem], source_credibility: str | None, resolver: Resolver,
           source_kind: str) -> IngestResult:
    """Insert new documents and assign each to a cluster. ``source_credibility`` overrides per-domain tiers (RSS
    feeds from a known publisher); GDELT items are tiered by domain."""
    now = get_clock().now()
    res = IngestResult(fetched=len(items))
    recent: list[NewsCluster] = list(db.scalars(select(NewsCluster).where(
        NewsCluster.last_published_at >= now - CLUSTER_WINDOW)))
    for it in items:
        h = tx.content_hash(it.title, it.url)
        if db.scalar(select(Document.id).where(Document.content_hash == h)) is not None:
            res.duplicates += 1
            continue
        published = it.published_at
        estimated = bool(it.extra.get("estimated")) or published is None
        if published is None or published > now + FUTURE_SLACK:
            published, estimated = now, True  # never let a feed claim a future timestamp
        domain = it.domain or tx.domain_of(it.url)
        cred = source_credibility or domain_credibility(domain)
        flags = sorted(set(tx.injection_flags(it.title, it.summary)) | set(it.extra.get("raw_flags") or []))
        toks = tx.tokens(it.title)
        sim = tx.simhash(it.title)
        matches = resolver.resolve(f"{it.title}. {it.summary}")
        cluster = next((c for c in recent if abs((c.last_published_at - published).total_seconds())
                        <= CLUSTER_WINDOW.total_seconds() and tx.near_duplicate(sim, toks, c.simhash, c.tokens)),
                       None)
        if cluster is None:
            cluster = NewsCluster(first_published_at=published, last_published_at=published, headline=it.title,
                                  size=0, domains={}, top_credibility=cred, verification="UNVERIFIED", simhash=sim,
                                  tokens=toks, relevant=False, status="new", updated_at=now)
            db.add(cluster)
            db.flush()
            recent.append(cluster)
            res.new_clusters += 1
        else:
            res.joined_clusters += 1
        doc = Document(source_id=it.source_id, source_kind=source_kind, url=tx.canonical_url(it.url), domain=domain,
                       title=it.title, summary=it.summary or None, language=it.language, published_at=published,
                       published_estimated=estimated, ingested_at=now, content_hash=h, simhash=sim, credibility=cred,
                       licence_class="SUMMARY_ONLY", injection_flags=flags, cluster_id=cluster.id)
        db.add(doc)
        db.flush()
        for m in matches:
            db.add(DocumentEntity(doc_id=doc.id, cluster_id=cluster.id, kind=m.kind, ref=m.ref,
                                  instrument_token=m.instrument_token, mention=m.mention[:500], method=m.method,
                                  score=m.score))
        _update_cluster(cluster, doc, cred, matches, now)
        res.inserted += 1
        res.flagged += bool(flags)
        res.cluster_ids.add(cluster.id)
    db.flush()
    return res


def _update_cluster(c: NewsCluster, doc: Document, cred: str, matches: list[Match], now: datetime) -> None:
    domains = dict(c.domains or {})
    key = doc.domain or doc.source_id
    if _rank(cred) > _rank(domains.get(key, "social")) or key not in domains:
        domains[key] = cred
    c.domains = domains
    c.size += 1
    c.first_published_at = min(c.first_published_at, doc.published_at)
    if c.first_doc_id is None:
        c.first_doc_id, c.headline = doc.id, doc.title  # first report seen
    elif _rank(cred) > _rank(c.top_credibility):
        c.headline = doc.title  # the headline follows the most credible report
    c.top_credibility = max(c.top_credibility, cred, key=_rank)
    c.last_published_at = max(c.last_published_at, doc.published_at)
    c.verification = verification(domains)
    c.relevant = c.relevant or is_relevant(matches, cred)
    if c.status == "classified":
        c.status = "new"  # new evidence arrived: classification is refreshed (cached by content hash)
    c.updated_at = now
