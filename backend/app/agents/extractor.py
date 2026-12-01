"""Supply-chain & Exposure agent (spec §8.3): extract exposure claims from a company's own PDF disclosures.

Every claim must quote text that actually appears on the cited page (checked by code after the model answers);
numbers must appear in the quote; counterparties are resolved deterministically. Claims are stored ``pending`` and
count in decisions only after you verify them. Runs only with an API key and within the budget.
"""

from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import llm
from app.db.models import KgClaim
from app.graph import store
from app.news.entities import Resolver
from app.news.text import neutralise

AGENT = "exposure_extractor"
PROMPT_VERSION = "exposure_extractor_v1"
EXTRACTOR_VERSION = "ext-1.0"
PAGES_PER_CALL = 30
MAX_BYTES = 30 * 1024 * 1024
REL_TYPES = ["REVENUE_EXPOSURE", "INPUT_COST_EXPOSURE", "CURRENCY_EXPOSURE", "SUPPLIES_TO", "CUSTOMER_OF",
             "COMPETES_WITH", "OWNS", "PART_OF_GROUP", "REGULATED_BY"]
TO_TYPES = ["country", "segment", "commodity", "currency", "company", "organisation", "facility", "brand", "group",
            "regulator"]
UNITS = ["pct_revenue", "pct_cost", "pct_assets", "flag"]
WS = re.compile(r"\s+")


class ExtractionError(ValueError):
    pass


def _norm(s: str) -> str:
    return WS.sub(" ", s.replace(" ", " ")).strip().lower()


def pdf_pages(data: bytes) -> list[str]:
    try:
        reader = PdfReader(io.BytesIO(data))
        return [(p.extract_text() or "") for p in reader.pages]
    except Exception as e:  # malformed / encrypted PDFs
        raise ExtractionError(f"could not read PDF: {e}") from None


def schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "claims": {"type": "array", "items": {
                "type": "object",
                "properties": {"rel_type": {"type": "string", "enum": REL_TYPES},
                               "to_type": {"type": "string", "enum": TO_TYPES}, "to_name": {"type": "string"},
                               "weight": {"type": "number"}, "unit": {"type": "string", "enum": UNITS},
                               "page": {"type": "integer"}, "quote": {"type": "string"},
                               "confidence": {"type": "number"}},
                "required": ["rel_type", "to_type", "to_name", "weight", "unit", "page", "quote", "confidence"],
                "additionalProperties": False}},
            "injection_suspected": {"type": "boolean"},
        },
        "required": ["claims", "injection_suspected"],
        "additionalProperties": False,
    }


def system_prompt() -> str:
    return (Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")


def render(symbol: str, pages: list[tuple[int, str]]) -> str:
    parts = [f"Company: NSE:{symbol}. Pages follow.", ""]
    for n, text in pages:
        parts += [f'<untrusted_content source_id="page:{n}">', neutralise(text), "</untrusted_content>", ""]
    parts.append("Extract the exposure facts.")
    return "\n".join(parts)


def validate_claim(c: dict[str, Any], page_texts: dict[int, str]) -> tuple[dict[str, Any] | None, str | None]:
    """Keep a claim only if its quote is on the cited page; drop a weight the quote does not state."""
    page, quote = c.get("page"), str(c.get("quote") or "")
    if page not in page_texts:
        return None, f"page {page} not in this batch"
    if len(quote.strip()) < 20:
        return None, "quote shorter than 20 characters"
    if _norm(quote) not in _norm(page_texts[page]):
        return None, "quote not found on the cited page"
    out = dict(c)
    w = c.get("weight")
    if not isinstance(w, int | float) or w < 0:
        out["weight"] = None
    else:
        digits = re.sub(r"\.0+$", "", f"{w:g}")
        if digits not in quote:
            out["weight"], out["weight_dropped"] = None, "number not in the quote"
    out["confidence"] = max(0.0, min(1.0, float(c.get("confidence") or 0)))
    return out, None


def _target(db: Session, resolver: Resolver, to_type: str, name: str) -> Any:
    m = resolver.lookup_mention(name)
    if m is not None and m.kind == "company" and to_type in ("company", "organisation"):
        return store.entity(db, "company", m.ref, name, m.instrument_token)
    if m is not None and m.kind in ("commodity", "country", "regulator"):
        return store.entity(db, m.kind, m.ref, m.ref)
    etype = to_type if to_type != "currency" else "currency"
    return store.entity(db, etype, name, name)


def extract(db: Session, symbol: str, file_name: str, data: bytes, actor: str, api: Any = None) -> dict[str, Any]:
    if len(data) > MAX_BYTES:
        raise ExtractionError("PDF larger than 30 MB")
    company = store._company(db, symbol)
    digest = hashlib.sha256(data).hexdigest()
    source_ref = f"{file_name} (sha256:{digest[:12]})"
    if db.scalar(select(KgClaim.id).where(KgClaim.source_ref == source_ref).limit(1)) is not None:
        return {"duplicate": True, "source": source_ref}
    pages = pdf_pages(data)
    texts = {i + 1: t for i, t in enumerate(pages) if t.strip()}
    if not texts:
        raise ExtractionError("no extractable text (scanned PDF? OCR is not supported yet)")
    resolver = Resolver.from_db(db)
    kept = dropped = 0
    reasons: dict[str, int] = {}
    cost = 0.0
    calls = 0
    injection = False
    numbers = sorted(texts)
    for i in range(0, len(numbers), PAGES_PER_CALL):
        batch = {n: texts[n] for n in numbers[i:i + PAGES_PER_CALL]}
        user = render(company.key, list(batch.items()))
        chash = llm.content_hash(PROMPT_VERSION, digest, str(i))
        res = llm.call_json(db, agent=AGENT, prompt_version=PROMPT_VERSION, system=system_prompt(), user=user,
                            schema=schema(), max_tokens=8000, critical=False, chash=chash, api=api)
        calls += 1
        cost += res.cost_inr
        injection = injection or bool(res.data.get("injection_suspected"))
        for c in res.data.get("claims") or []:
            ok, why = validate_claim(c, batch)
            if ok is None:
                dropped += 1
                reasons[why or "?"] = reasons.get(why or "?", 0) + 1
                continue
            dst = _target(db, resolver, ok["to_type"], ok["to_name"])
            rel = store.relationship(db, company, dst, ok["rel_type"], "extracted", weight=ok["weight"],
                                     unit=ok["unit"])
            store.add_claim(db, rel, "extracted", source_ref, ok["confidence"], page=ok["page"], quote=ok["quote"],
                            extractor_version=EXTRACTOR_VERSION)
            kept += 1
    return {"duplicate": False, "source": source_ref, "pages": len(pages), "pages_with_text": len(texts),
            "calls": calls, "cost_inr": round(cost, 4), "claims_kept": kept, "claims_dropped": dropped,
            "drop_reasons": reasons, "injection_suspected": injection,
            "note": "claims are pending: verify them in the Knowledge Graph screen before they count"}
