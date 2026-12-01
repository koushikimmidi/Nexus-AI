"""Build the graph's official structure: companies, industries, index membership (exchange classification, verified),
plus commodity / country / regulator / sector / factor entities from config. Idempotent; run nightly and on demand."""

from __future__ import annotations

from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import IndexConstituent, Instrument
from app.graph import store
from app.news.sources import CONFIG_DIR as NEWS_CONFIG
from app.portfolio.exposure import FACTORS


def sync_structure(db: Session) -> dict[str, int]:
    out = {"companies": 0, "industry_links": 0, "index_links": 0, "config_entities": 0}
    raw = yaml.safe_load((NEWS_CONFIG / "entities.yaml").read_text(encoding="utf-8"))
    for kind in ("commodity", "country", "regulator", "sector"):
        for key, words in (raw.get(kind) or {}).items():
            store.entity(db, kind, key, key.replace("_", " ").title(), aliases=list(words))
            out["config_entities"] += 1
    for f in FACTORS:
        store.entity(db, "factor", f, f.upper())
        out["config_entities"] += 1
    names: dict[str, tuple[str, int]] = {
        sym: (name or sym, tok) for sym, name, tok in db.execute(
            select(Instrument.tradingsymbol, Instrument.name, Instrument.instrument_token).where(
                Instrument.exchange == "NSE", Instrument.segment == "NSE", Instrument.instrument_type == "EQ",
                Instrument.delisted_at.is_(None)))}
    rows = db.scalars(select(IndexConstituent).where(IndexConstituent.instrument_token.is_not(None))).all()
    seen: set[str] = set()
    for c in rows:
        sym = c.tradingsymbol
        name, tok = names.get(sym, (c.company_name or sym, int(c.instrument_token or 0)))
        comp = store.entity(db, "company", sym, c.company_name or name, tok or None,
                            aliases=[a for a in [c.company_name, name] if a])
        if sym not in seen:
            seen.add(sym)
            out["companies"] += 1
        if c.industry and c.valid_to is None:
            ind = store.entity(db, "industry", c.industry, c.industry)
            rel = store.relationship(db, comp, ind, "BELONGS_TO", "exchange", unit="flag")
            store.add_claim(db, rel, "exchange", c.source, 1.0, quote=f"Industry: {c.industry}", status="verified")
            out["industry_links"] += 1
        idx = store.entity(db, "index", c.index_name, c.index_name)
        rel = store.relationship(db, comp, idx, "BELONGS_TO", "exchange", unit="flag", valid_from=c.valid_from,
                                 valid_to=c.valid_to)
        store.add_claim(db, rel, "exchange", c.source, 1.0, quote=f"Constituent of {c.index_name}",
                        status="verified")
        out["index_links"] += 1
    db.flush()
    return out


def summary(db: Session) -> dict[str, Any]:
    from sqlalchemy import func

    from app.db.models import KgClaim, KgEntity, KgRelationship

    return {
        "entities": dict(db.execute(select(KgEntity.type, func.count()).group_by(KgEntity.type)).all()),
        "relationships": dict(db.execute(select(KgRelationship.type, func.count())
                                         .group_by(KgRelationship.type)).all()),
        "claims": dict(db.execute(select(KgClaim.status, func.count()).group_by(KgClaim.status)).all()),
    }
