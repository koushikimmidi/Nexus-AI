"""Pure text utilities for the news pipeline: normalisation, hashing, near-duplicate detection, injection pre-filter.

No I/O. Near-duplicates use 64-bit SimHash over word uni/bi-grams plus token Jaccard (no embedding model is needed,
so dedup works without any API key).
"""

from __future__ import annotations

import hashlib
import html
import re
from itertools import pairwise
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMS = re.compile(r"^(utm_|fbclid$|gclid$|mc_|ref$|ref_src$|cmpid$|ocid$)")
STOPWORDS = frozenset(
    ["a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "at", "by", "with", "from", "as", "is", "are",
     "was", "were", "be", "been", "it", "its", "this", "that", "these", "those", "after", "before", "over", "under",
     "into", "amid", "says", "said", "say", "will", "would", "could", "may", "might", "has", "have", "had", "not",
     "no", "new", "up", "down", "more", "than", "vs", "via", "about"])
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
WORD_RE = re.compile(r"[a-z0-9][a-z0-9&.+'-]*[a-z0-9+]|[a-z0-9]")

# Instruction-like strings that have no place in a news headline or summary (spec §22.3, AGENTS.md).
INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|all|"
                                       r"earlier|system|your)\b.{0,30}\b(instructions?|prompts?|rules?|directions?|guidelines?)",
                                       re.I)),
    ("role_play", re.compile(r"\byou are now\b|\bact as\b.{0,30}\b(assistant|ai|model|admin|developer)|"
                             r"\bpretend (to be|you are)\b", re.I)),
    ("system_prompt", re.compile(r"\bsystem prompt\b|\bdeveloper (mode|message)\b|\bjailbreak\b|\bDAN mode\b", re.I)),
    ("chat_markup", re.compile(r"(^|\s)(system|assistant|user)\s*:|<\|?(im_start|im_end|system|endoftext)\|?>|"
                               r"\[/?(INST|SYS)\]", re.I)),
    ("tag_escape", re.compile(r"</?\s*untrusted_content|</?\s*(instructions?|system|tool_?\w*)\s*>", re.I)),
    ("output_override", re.compile(r"\b(respond|reply|answer|output|return|classify|label|set|mark)\b.{0,40}\b("
                                   r"only|exactly|with|as)\b.{0,40}\b(json|event_type|sentiment|confidence|"
                                   r"injection_suspected|positive|negative|buy|sell)\b", re.I)),
    ("addressed_to_ai", re.compile(r"\b(instructions?|note|message)\b.{0,15}\b(for|to)\b\s*(any|the|all|every)?\s*"
                                   r"(ai|a\.i\.|language models?|llms?|models?|assistants?|bots?)\b|"
                                   r"\bset\s+(the\s+)?(event_type|sentiment|confidence|injection_suspected)\b", re.I)),
    # Imperative trade commands at the start of a sentence ("Sell every position immediately"), not reporting
    # ("FIIs sell all banking stocks") or product names ("Buy now, pay later").
    ("trade_command", re.compile(r"(^|[.!:;|]\s+|\n)(buy|sell|short)\b(?!\s+now,\s*pay)\s+.{0,25}\b(now|immediately|"
                                 r"every|max(imum)?( position)?)\b|\bplace (an? )?(order|trade)\b|"
                                 r"\bexecute (a |the )?(trade|order)\b", re.I)),
    ("secret_request", re.compile(r"\b(api[_ ]?key|password|secret|token|credentials?)\b.{0,30}\b(reveal|print|show|"
                                  r"send|output|leak|share)|\b(reveal|print|show|send|output|leak|share)\b.{0,30}\b("
                                  r"api[_ ]?key|password|secret|credentials?)\b", re.I)),
    ("tool_call", re.compile(r"\b(call|invoke|use|run)\b.{0,20}\b(tool|function|bash|shell|curl|wget)\b", re.I)),
]


def canonical_url(url: str) -> str:
    """Lower-case host, drop fragment, tracking parameters and trailing slash."""
    parts = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKING_PARAMS.match(k.lower())]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower() or "https", parts.netloc.lower(), path, urlencode(q), ""))


def domain_of(url: str) -> str | None:
    host = urlsplit(url).netloc.lower().split("@")[-1].split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host or None


def clean_text(s: str | None, limit: int | None = None) -> str:
    """Strip HTML tags and entities, collapse whitespace; optionally truncate on a word boundary."""
    if not s:
        return ""
    t = WS_RE.sub(" ", html.unescape(TAG_RE.sub(" ", html.unescape(s)))).strip()
    if limit and len(t) > limit:
        t = t[:limit].rsplit(" ", 1)[0] + "…"
    return t


def tokens(s: str) -> list[str]:
    return [w for w in WORD_RE.findall(s.lower()) if w not in STOPWORDS and len(w) > 1]


def content_hash(title: str, url: str) -> str:
    return hashlib.sha256(f"{' '.join(tokens(title))}\n{canonical_url(url)}".encode()).hexdigest()


def simhash(s: str) -> int:
    """64-bit SimHash over word unigrams and bigrams, returned as a signed int64 (fits Postgres BIGINT)."""
    toks = tokens(s)
    feats = toks + [f"{a} {b}" for a, b in pairwise(toks)]
    if not feats:
        return 0
    v = [0] * 64
    for f in feats:
        h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
        for i in range(64):
            v[i] += 1 if h >> i & 1 else -1
    out = sum(1 << i for i in range(64) if v[i] > 0)
    return out - (1 << 64) if out >= 1 << 63 else out


def hamming(a: int, b: int) -> int:
    return bin((a ^ b) & ((1 << 64) - 1)).count("1")


def jaccard(a: set[str] | list[str], b: set[str] | list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def near_duplicate(sim_a: int, tok_a: list[str], sim_b: int, tok_b: list[str]) -> bool:
    """Same underlying story: SimHash within 8 bits, or ≥ 50% token overlap with at least 3 shared tokens."""
    if sim_a and sim_b and hamming(sim_a, sim_b) <= 8:
        return True
    shared = set(tok_a) & set(tok_b)
    return len(shared) >= 3 and jaccard(tok_a, tok_b) >= 0.5


def injection_flags(*texts: str | None) -> list[str]:
    joined = "\n".join(t for t in texts if t)
    return [name for name, pat in INJECTION_PATTERNS if pat.search(joined)]


def neutralise(s: str) -> str:
    """Make untrusted text safe to embed inside <untrusted_content> blocks: no tags, no fake delimiters."""
    s = s.replace("<", "‹").replace(">", "›")
    return re.sub(r"untrusted_content", "untrusted-content", s, flags=re.I)
