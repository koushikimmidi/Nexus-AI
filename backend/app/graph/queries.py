"""The four §8.5 queries, answered with evidence (sensitivities with SE and sample size; claims with source and quote).
Only *verified* relationships count as declared exposure; pending claims are listed separately for review."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import IndexConstituent, Instrument, KgClaim, KgEntity, KgRelationship, PaperPosition
from app.events import factors as fx

FACTOR_TO_ENTITY = {"brent": ("commodity", "crude_oil"), "usdinr": ("factor", "usdinr")}


def _claims(db: Session, rel_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    out: dict[int, list[dict[str, Any]]] = {}
    if rel_ids:
        for c in db.scalars(select(KgClaim).where(KgClaim.rel_id.in_(rel_ids), KgClaim.status != "rejected")):
            out.setdefault(c.rel_id, []).append({"id": c.id, "status": c.status, "source": c.source_ref, "page": c.page,
                                                 "quote": c.quote, "confidence": c.confidence})
    return out


def _symbols(db: Session, tokens: list[int]) -> dict[int, str]:
    return dict(db.execute(select(Instrument.instrument_token, Instrument.tradingsymbol)
                           .where(Instrument.instrument_token.in_(tokens))).all()) if tokens else {}


def declared(db: Session, rel_type: str, to_type: str, to_key: str,
             verified_only: bool = False) -> list[dict[str, Any]]:
    """Companies with a relationship of ``rel_type`` to an entity, ranked by weight (e.g. % of revenue)."""
    target = db.scalar(select(KgEntity).where(KgEntity.type == to_type, KgEntity.key == to_key))
    if target is None:
        return []
    q = select(KgRelationship, KgEntity).join(KgEntity, KgEntity.id == KgRelationship.from_id).where(
        KgRelationship.to_id == target.id, KgRelationship.type == rel_type, KgRelationship.valid_to.is_(None))
    if verified_only:
        q = q.where(KgRelationship.verified.is_(True))
    rows = db.execute(q).all()
    claims = _claims(db, [r.id for r, _ in rows])
    out = [{"symbol": e.key, "name": e.name, "token": e.instrument_token, "weight": r.weight, "unit": r.unit,
            "verified": r.verified, "confidence": r.confidence, "claims": claims.get(r.id, [])} for r, e in rows]
    return sorted(out, key=lambda x: (not x["verified"], -(x["weight"] or 0), x["symbol"]))


def factor_shock(db: Session, factor: str, move_pct: float, top: int = 15) -> dict[str, Any]:
    """'Brent rose 6% overnight — which stocks are most negatively/positively sensitive, and which declare exposure?'"""
    f = fx.config()["factors"].get(factor)
    if f is None:
        raise ValueError(f"unknown factor {factor!r}")
    move = move_pct / 100 if f["transform"] == "logret" else move_pct
    sens = fx.latest(db, factor)
    syms = _symbols(db, list(sens))
    rows = []
    for t, s in sens.items():
        if s.beta is None or not s.se:
            continue
        rows.append({"symbol": syms.get(t, str(t)), "token": t, "beta": s.beta, "se": s.se,
                     "t": round(s.beta / s.se, 2),
                     "n": s.n, "r2": s.r2, "as_of": s.as_of, "expected_move_pct": round(s.beta * move * 100, 3),
                     "range_pct": [round((s.beta - 1.96 * s.se) * move * 100, 3),
                                   round((s.beta + 1.96 * s.se) * move * 100, 3)],
                     "significant": abs(s.beta / s.se) >= 2})
    sig = [r for r in rows if r["significant"]]

    def mv(r: dict[str, Any]) -> float:
        return float(r["expected_move_pct"])

    neg = sorted((r for r in sig if mv(r) < 0), key=mv)[:top]
    pos = sorted((r for r in sig if mv(r) > 0), key=lambda r: -mv(r))[:top]
    decl: list[dict[str, Any]] = []
    disagreements = []
    ent = FACTOR_TO_ENTITY.get(factor)
    if ent:
        rel = "INPUT_COST_EXPOSURE" if factor == "brent" else "CURRENCY_EXPOSURE"
        decl = declared(db, rel, *ent)
        by_sym = {r["symbol"]: r for r in rows}
        for d in decl:
            e = by_sym.get(d["symbol"])
            if d["verified"] and (e is None or not e["significant"]):
                disagreements.append({"symbol": d["symbol"], "issue": "declared exposure but no significant observed "
                                      "sensitivity" if e else "declared exposure but no sensitivity computed"})
    return {"factor": factor, "label": f["label"], "move_pct": move_pct, "computed_for": len(rows),
            "significant": len(sig), "most_negative": neg, "most_positive": pos, "declared": decl,
            "disagreements": disagreements, "method": f"{fx.METHOD}, {fx.WINDOW}-day OLS; range = β ± 1.96·SE",
            "note": None if rows else "no sensitivities yet: they are computed after the close once candles and "
                                      "factor data are stored"}


def owner(db: Session, q: str) -> dict[str, Any]:
    """'USFDA import alert on a plant — which company owns it, and how much US revenue does it have?'"""
    like = f"%{q.strip()}%"
    hits = db.scalars(select(KgEntity).where(KgEntity.type.in_(["facility", "brand", "organisation"]),
                                             KgEntity.name.ilike(like) | KgEntity.key.ilike(like)).limit(10)).all()
    results = []
    for h in hits:
        rels = db.execute(select(KgRelationship, KgEntity).join(KgEntity, KgEntity.id == KgRelationship.from_id).where(
            KgRelationship.to_id == h.id, KgRelationship.type == "OWNS")).all()
        claims = _claims(db, [r.id for r, _ in rels])
        for r, comp in rels:
            us = [d for d in declared(db, "REVENUE_EXPOSURE", "country", "usa") if d["symbol"] == comp.key]
            results.append({"asset": h.name, "asset_type": h.type, "owner": comp.key, "owner_name": comp.name,
                            "verified": r.verified, "claims": claims.get(r.id, []),
                            "us_revenue": us[0] if us else None})
    return {"query": q, "results": results,
            "note": None if results else "no matching facility/brand on file. Plants and brands enter the graph from "
                                         "annual-report extraction (needs the Anthropic key) or the claims CSV."}


def exposed(db: Session, rel_type: str, to_type: str, to_key: str, industry: str | None = None) -> dict[str, Any]:
    """'US tariff on Indian textiles — list exposed exporters ranked by US revenue share.'"""
    rows = declared(db, rel_type, to_type, to_key)
    if industry:
        inds = dict(db.execute(select(IndexConstituent.tradingsymbol, IndexConstituent.industry).where(
            IndexConstituent.industry.is_not(None))).all())
        rows = [r for r in rows if industry.lower() in (inds.get(r["symbol"]) or "").lower()]
    return {"relationship": rel_type, "to": f"{to_type}:{to_key}", "industry": industry,
            "verified": [r for r in rows if r["verified"]], "pending_review": [r for r in rows if not r["verified"]],
            "note": None if rows else "no declared exposures on file for this target yet"}


def shared_exposure(db: Session, symbols: list[str] | None = None, min_t: float = 2.0) -> dict[str, Any]:
    """'Which of my holdings share exposure to the same macro factor?' Holdings = paper positions unless given."""
    if symbols:
        toks = dict(db.execute(select(Instrument.tradingsymbol, Instrument.instrument_token).where(
            Instrument.exchange == "NSE", Instrument.tradingsymbol.in_([s.upper() for s in symbols]))).all())
    else:
        held = list(db.scalars(select(PaperPosition.instrument_token).where(PaperPosition.qty != 0)))
        toks = {v: k for k, v in _symbols(db, held).items()}
    groups = []
    for factor in [*fx.config()["factors"], "sector"]:
        sens = fx.latest(db, factor, list(toks.values()))
        by_sign: dict[str, list[dict[str, Any]]] = {"positive": [], "negative": []}
        for sym, t in toks.items():
            s = sens.get(t)
            if s and s.beta is not None and s.se and abs(s.beta / s.se) >= min_t:
                by_sign["positive" if s.beta > 0 else "negative"].append(
                    {"symbol": sym, "beta": s.beta, "se": s.se, "n": s.n})
        for sign, members in by_sign.items():
            if len(members) >= 2:
                groups.append({"factor": factor, "sign": sign, "members": members})
    declared_shared: list[dict[str, Any]] = []
    comp_ids = {e.id: e.key for e in db.scalars(select(KgEntity).where(KgEntity.type == "company",
                                                                     KgEntity.key.in_(list(toks))))}
    by_target: dict[tuple[str, int], list[str]] = {}
    for r in db.scalars(select(KgRelationship).where(KgRelationship.from_id.in_(list(comp_ids)),
                                                     KgRelationship.verified.is_(True),
                                                     KgRelationship.type != "BELONGS_TO")):
        by_target.setdefault((r.type, r.to_id), []).append(comp_ids[r.from_id])
    for (rtype, to_id), shared in by_target.items():
        if len(shared) >= 2:
            tgt = db.get(KgEntity, to_id)
            declared_shared.append({"relationship": rtype, "to": f"{tgt.type}:{tgt.key}" if tgt else str(to_id),
                                    "members": sorted(shared)})
    return {"holdings": sorted(toks), "empirical": groups, "declared": declared_shared,
            "rule": f"|β/SE| ≥ {min_t} on the {fx.WINDOW}-day window, same sign",
            "note": None if toks else "no holdings (pass symbols, or open paper positions)"}
