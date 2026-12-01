"""Read-only analysis of a set of holdings against the active risk limits (spec §25)."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import get_clock, to_ist
from app.db.models import Instrument
from app.portfolio.exposure import FACTORS, closes, clusters, correlation, stock_returns
from app.risk.config import RiskConfig
from app.risk.engine import Holding


def analyze(db: Session, positions: list[Holding], equity: float, cfg: RiskConfig) -> dict[str, Any]:
    today = to_ist(get_clock().now()).date()
    syms = dict(db.execute(select(Instrument.instrument_token, Instrument.tradingsymbol).where(
        Instrument.instrument_token.in_([p.instrument_token for p in positions]))).all()) if positions else {}
    values = {p.instrument_token: p.qty * p.price for p in positions}
    gross = sum(values.values())
    weights = {t: (100 * v / equity if equity else 0.0) for t, v in values.items()}
    sector: dict[str, float] = defaultdict(float)
    for p in positions:
        sector[p.sector or "Unclassified"] += values[p.instrument_token]
    factor_exp: dict[str, float | None] = {}
    for f in FACTORS:
        known = [p for p in positions if f in p.betas]
        exposure = sum(values[p.instrument_token] * p.betas[f] for p in known) / equity if known and equity else None
        factor_exp[f] = round(exposure, 4) if exposure is not None else None
    rets = {p.instrument_token: stock_returns(closes(db, p.instrument_token, today - timedelta(days=200), today))[-60:]
            for p in positions}
    toks = [p.instrument_token for p in positions]
    corr = {(a, b): correlation(rets[a], rets[b]) for i, a in enumerate(toks) for b in toks[i + 1 :]}
    groups = clusters(toks, corr, cfg.correlation_threshold)
    hhi = sum((v / gross) ** 2 for v in values.values()) if gross else 0.0
    breaches = []
    for t, w in weights.items():
        if w > cfg.max_allocation_pct:
            breaches.append(f"{syms.get(t, t)} is {w:.1f}% of equity (limit {cfg.max_allocation_pct}%)")
    for s, v in sector.items():
        if equity and 100 * v / equity > cfg.max_sector_pct and s != "Unclassified":
            breaches.append(f"sector {s} is {100 * v / equity:.1f}% (limit {cfg.max_sector_pct}%)")
    for g in groups:
        gv = 100 * sum(values[t] for t in g) / equity if equity else 0.0
        if gv > cfg.max_correlated_cluster_pct:
            breaches.append(f"correlated cluster {[syms.get(t, t) for t in g]} is {gv:.1f}% "
                            f"(limit {cfg.max_correlated_cluster_pct}%)")
    for f, e in factor_exp.items():
        if e is not None and abs(e) > cfg.max_factor_exposure:
            breaches.append(f"{f} exposure {e:+.3f} (limit ±{cfg.max_factor_exposure})")
    return {
        "equity": round(equity, 2), "gross_pct": round(100 * gross / equity, 2) if equity else 0.0,
        "positions": [{"symbol": syms.get(p.instrument_token, str(p.instrument_token)), "qty": p.qty,
                       "value": round(values[p.instrument_token], 2),
                       "weight_pct": round(weights[p.instrument_token], 2), "sector": p.sector, "betas": p.betas}
                      for p in sorted(positions, key=lambda x: -values[x.instrument_token])],
        "sectors": [{"sector": s, "value": round(v, 2), "pct": round(100 * v / equity, 2) if equity else 0.0}
                    for s, v in sorted(sector.items(), key=lambda kv: -kv[1])],
        "factor_exposure": factor_exp, "factor_limit": cfg.max_factor_exposure,
        "clusters": [[syms.get(t, str(t)) for t in g] for g in groups],
        "concentration_hhi": round(hhi, 4),
        "breaches": breaches,
        "note": "Betas use data public at the time (exposure-1.0); missing betas are shown as unknown, not zero.",
    }
