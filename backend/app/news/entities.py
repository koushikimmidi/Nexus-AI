"""Deterministic entity resolution (spec §9.1 step 5, AGENTS.md: "the LLM only proposes mentions").

Company aliases come from the instrument master and imported index files (official names, with legal suffixes
removed); commodities, countries, regulators, sectors and indices from config/news/entities.yaml. Matching is on
word boundaries over n-grams; bare uppercase tickers count only outside a stoplist, at a lower score.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import IndexConstituent, Instrument
from app.news.sources import CONFIG_DIR

SUFFIXES = re.compile(r"\b(limited|ltd|ltd\.|pvt|private|corporation|corp|company|co|inc|plc|\(india\)|india)\.?$",
                      re.I)
NORM_RE = re.compile(r"[^a-z0-9&+ ]")
TOKEN_RE = re.compile(r"[A-Za-z0-9&+.'-]+")
COMMON_WORDS = frozenset(
    ["bank", "power", "steel", "finance", "energy", "capital", "global", "india", "indian", "national", "gold",
     "silver", "cement", "chemicals", "motors", "infra", "metals", "oil", "gas", "life", "insurance", "housing",
     "industries", "international", "united", "state", "general", "star", "sun", "titan", "trent", "ideal", "zen",
     "tata", "adani", "birla", "reliance"])


@dataclass(frozen=True)
class Match:
    kind: str
    ref: str
    mention: str
    method: str
    score: float
    instrument_token: int | None = None


def norm(s: str) -> str:
    return " ".join(NORM_RE.sub(" ", s.lower()).split())


def company_aliases(name: str) -> list[str]:
    """'Tata Consultancy Services Limited' → ['tata consultancy services']; strips stacked suffixes."""
    n = norm(name)
    prev = None
    while prev != n:
        prev = n
        n = norm(SUFFIXES.sub("", n))
    out = {n} if n else set()
    return [a for a in out if len(a) >= 4]


class Resolver:
    def __init__(self, aliases: dict[str, Match], tickers: dict[str, Match], stoplist: set[str]) -> None:
        self.aliases = aliases
        self.tickers = tickers
        self.stoplist = stoplist
        self.max_n = max((len(a.split()) for a in aliases), default=1)

    @classmethod
    def from_config(cls, companies: list[tuple[str, str, int | None]], path: Path = CONFIG_DIR / "entities.yaml",
                    ) -> Resolver:
        """``companies``: (symbol, official name, instrument_token)."""
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        aliases: dict[str, Match] = {}
        for kind in ("commodity", "country", "regulator", "sector", "index"):
            for ref, words in (raw.get(kind) or {}).items():
                for w in words:
                    aliases.setdefault(norm(w), Match(kind, ref, w, "keyword", 0.9))
        tickers: dict[str, Match] = {}
        for sym, name, tok in companies:
            for a in company_aliases(name or ""):
                single = len(a.split()) == 1
                if single and a in COMMON_WORDS:
                    continue  # one generic word ("titan", "power") is too ambiguous on its own
                aliases.setdefault(a, Match("company", sym, a, "alias", 0.85 if single else 1.0, tok))
            if len(sym) >= 3 and sym.isalpha():
                tickers[sym] = Match("company", sym, sym, "ticker", 0.7, tok)
        return cls(aliases, tickers, {s.upper() for s in raw.get("ticker_stoplist") or []})

    @classmethod
    def from_db(cls, db: Session) -> Resolver:
        names: dict[str, tuple[str, int | None]] = {}
        for sym, name, tok in db.execute(select(Instrument.tradingsymbol, Instrument.name, Instrument.instrument_token)
                                         .where(Instrument.exchange == "NSE", Instrument.segment == "NSE",
                                                Instrument.instrument_type == "EQ", Instrument.delisted_at.is_(None))):
            names[sym] = (name or "", tok)
        for sym, cname, ctok in db.execute(select(IndexConstituent.tradingsymbol, IndexConstituent.company_name,
                                                  IndexConstituent.instrument_token)
                                           .where(IndexConstituent.company_name.is_not(None))):
            prev = names.get(sym, ("", None))
            names[sym] = (cname or prev[0], ctok if ctok is not None else prev[1])
        return cls.from_config([(s, n, t) for s, (n, t) in names.items()])

    def resolve(self, text: str) -> list[Match]:
        """All distinct (kind, ref) matches in ``text``, best score kept."""
        raw_tokens = TOKEN_RE.findall(text)
        words = [norm(t) for t in raw_tokens]
        found: dict[tuple[str, str], Match] = {}
        i = 0
        while i < len(words):
            hit = None
            for n in range(min(self.max_n, len(words) - i), 0, -1):
                key = " ".join(w for w in words[i:i + n] if w)
                m = self.aliases.get(key)
                if m is not None:
                    hit, step = m, n
                    break
            if hit is not None:
                mention = " ".join(raw_tokens[i:i + step])
                k = (hit.kind, hit.ref)
                if k not in found or found[k].score < hit.score:
                    found[k] = Match(hit.kind, hit.ref, mention, hit.method, hit.score, hit.instrument_token)
                i += step
                continue
            tok = raw_tokens[i].strip(".'-")
            if tok.isupper() and tok not in self.stoplist and tok in self.tickers:
                m = self.tickers[tok]
                found.setdefault((m.kind, m.ref), m)
            i += 1
        return sorted(found.values(), key=lambda m: (m.kind, m.ref))

    def lookup_mention(self, mention: str) -> Match | None:
        """Resolve one LLM-proposed mention deterministically (exact alias or ticker)."""
        m = self.aliases.get(norm(mention))
        if m is not None:
            return m
        t = mention.strip().upper()
        return self.tickers.get(t) if t not in self.stoplist else None
