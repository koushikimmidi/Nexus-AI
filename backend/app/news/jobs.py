"""Scheduled news fetching (every 15 minutes) and classification (every 5 minutes, only with an API key)."""

from __future__ import annotations

import time
from typing import Any

import httpx

from app.core.clock import get_clock
from app.core.logging import get_logger
from app.db.models import NewsFetchRun
from app.db.session import new_session
from app.news.entities import Resolver
from app.news.pipeline import ingest
from app.news.sources import FeedError, RawItem, load_sources, parse_feed, parse_gdelt

log = get_logger("jobs.news")
MAX_BYTES = 5 * 1024 * 1024


class RateLimited(RuntimeError):
    pass


def _get(client: httpx.Client, url: str, params: dict[str, Any] | None = None) -> bytes:
    r = client.get(url, params=params)
    if r.status_code == 429 or (r.status_code == 200 and r.content[:40].lower().startswith(b"please limit")):
        raise RateLimited(r.text[:200])
    r.raise_for_status()
    if len(r.content) > MAX_BYTES:
        raise FeedError("response larger than 5 MB")
    return r.content


def _record(source_id: str, started: Any, status: str, fetched: int, inserted: int, error: str | None) -> None:
    with new_session() as db:
        db.add(NewsFetchRun(source_id=source_id, started_at=started, finished_at=get_clock().now(), status=status,
                            fetched=fetched, inserted=inserted, error=error))
        db.commit()


def _ingest(items: list[RawItem], credibility: str | None, kind: str) -> tuple[int, set[int]]:
    with new_session() as db:
        res = ingest(db, items, credibility, Resolver.from_db(db), kind)
        db.commit()
    return res.inserted, res.cluster_ids


def fetch_all(sleep: Any = time.sleep) -> dict[str, int]:
    cfg = load_sources()
    out: dict[str, int] = {}
    headers = {"User-Agent": cfg.get("user_agent", "nexus-research/0.1")}
    with httpx.Client(timeout=20, headers=headers, follow_redirects=True) as client:
        for src in cfg.get("rss") or []:
            if not src.get("enabled"):
                continue
            started = get_clock().now()
            try:
                items = parse_feed(_get(client, src["url"]), src["id"])
                n, _ = _ingest(items, src.get("credibility"), "rss")
                _record(src["id"], started, "ok", len(items), n, None)
                out[src["id"]] = n
            except RateLimited as e:
                _record(src["id"], started, "rate_limited", 0, 0, str(e))
            except (httpx.HTTPError, FeedError) as e:
                log.warning("news.fetch_failed", source=src["id"], error=str(e)[:300])
                _record(src["id"], started, "error", 0, 0, str(e)[:500])
        g = cfg.get("gdelt") or {}
        if g.get("enabled"):
            for i, q in enumerate(g.get("queries") or []):
                if i:
                    sleep(g.get("min_interval_seconds", 6))
                sid = f"gdelt_{i}"
                started = get_clock().now()
                try:
                    data = _get(client, g["endpoint"], {"query": q, "mode": "artlist", "format": "json",
                                                        "maxrecords": g.get("max_records", 75),
                                                        "timespan": g.get("timespan", "30min"), "sort": "datedesc"})
                    items = parse_gdelt(data, sid)
                    n, _ = _ingest(items, None, "gdelt")
                    _record(sid, started, "ok", len(items), n, None)
                    out[sid] = n
                except RateLimited as e:
                    _record(sid, started, "rate_limited", 0, 0, str(e))
                    break  # back off for the rest of this cycle
                except (httpx.HTTPError, FeedError) as e:
                    log.warning("news.fetch_failed", source=sid, error=str(e)[:300])
                    _record(sid, started, "error", 0, 0, str(e)[:500])
    log.info("news.fetched", **out)
    return out


def classify_pending(limit: int = 40) -> dict[str, int]:
    from app.agents.classifier import classify_pending as run

    with new_session() as db:
        out = run(db, limit)
        db.commit()
    return out
