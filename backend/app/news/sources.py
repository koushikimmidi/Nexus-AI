"""News source configuration and parsers (RSS 2.0, Atom, GDELT DOC 2.0 JSON).

Parsers are pure functions over bytes. Feeds are untrusted input: XML goes through defusedxml, every field is cleaned
and length-limited, and nothing from a feed is ever executed or followed automatically.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from defusedxml import ElementTree

from app.core.config import REPO_ROOT
from app.news.text import clean_text, domain_of, injection_flags

CONFIG_DIR = REPO_ROOT / "config" / "news"
TITLE_MAX, SUMMARY_MAX = 400, 600
CREDIBILITY_ORDER = ["social", "secondary", "established", "tier1", "primary"]


class FeedError(ValueError):
    pass


@dataclass
class RawItem:
    source_id: str
    url: str
    title: str
    summary: str
    published_at: datetime | None
    language: str | None = None
    domain: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@lru_cache
def load_sources(path: Path = CONFIG_DIR / "sources.yaml") -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return raw


@lru_cache
def load_credibility(path: Path = CONFIG_DIR / "credibility.yaml") -> dict[str, str]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {d: tier for tier in ("primary", "tier1", "established", "social") for d in raw.get(tier, [])}


def domain_credibility(domain: str | None, table: dict[str, str] | None = None) -> str:
    if not domain:
        return "secondary"
    table = table if table is not None else load_credibility()
    parts = domain.split(".")
    for i in range(len(parts) - 1):
        tier = table.get(".".join(parts[i:]))
        if tier:
            return tier
    return "secondary"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _date(s: str | None) -> datetime | None:
    if not s:
        return None
    s = s.strip()
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def parse_feed(data: bytes, source_id: str) -> list[RawItem]:
    """RSS 2.0 <item> or Atom <entry> elements."""
    try:
        root = ElementTree.fromstring(data)
    except Exception as e:  # defusedxml refuses DTDs/entities as well as malformed XML
        raise FeedError(f"not a valid feed: {e}") from None
    out: list[RawItem] = []
    for el in root.iter():
        name = _local(el.tag)
        if name not in ("item", "entry"):
            continue
        fields: dict[str, str] = {}
        link = ""
        for child in el:
            cn = _local(child.tag)
            if cn == "link":
                link = link or (child.get("href") or (child.text or "")).strip()
            elif child.text and cn not in fields:
                fields[cn] = child.text
        title = clean_text(fields.get("title"), TITLE_MAX)
        if not title or not link.startswith(("http://", "https://")):
            continue
        raw_summary = fields.get("description") or fields.get("summary") or fields.get("content")
        summary = clean_text(raw_summary, SUMMARY_MAX)
        raw_flags = injection_flags(fields.get("title"), raw_summary)  # before cleaning: catches HTML comments
        published = _date(fields.get("pubDate") or fields.get("published") or fields.get("updated")
                          or fields.get("date"))
        out.append(RawItem(source_id, link, title, summary, published, domain=domain_of(link),
                           extra={"raw_flags": raw_flags} if raw_flags else {}))
    return out


def parse_gdelt(data: bytes, source_id: str) -> list[RawItem]:
    """GDELT DOC 2.0 ``mode=artlist&format=json``. ``seendate`` is when GDELT saw the article (an upper bound on
    publication time), so items are marked as estimated."""
    text = data.decode("utf-8", errors="replace").strip()
    if not text.startswith("{"):
        raise FeedError(f"GDELT returned non-JSON: {text[:160]}")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as e:
        raise FeedError(f"GDELT JSON invalid: {e}") from None
    out: list[RawItem] = []
    for a in payload.get("articles") or []:
        url, title = str(a.get("url") or ""), clean_text(str(a.get("title") or ""), TITLE_MAX)
        if not title or not url.startswith(("http://", "https://")):
            continue
        seen = None
        sd = str(a.get("seendate") or "")
        try:
            seen = datetime.strptime(sd, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        except ValueError:
            seen = None
        out.append(RawItem(source_id, url, title, "", seen, language=a.get("language") or None,
                           domain=(a.get("domain") or domain_of(url) or "").lower() or None,
                           extra={"sourcecountry": a.get("sourcecountry"), "estimated": True}))
    return out
