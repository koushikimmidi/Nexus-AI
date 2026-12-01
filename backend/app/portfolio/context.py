"""Build Risk Engine inputs from stored data (instrument master, candles, snapshots, betas, regime, strategy state).

Anything not available is left ``None`` so the Risk Engine applies its missing-data rule; nothing is guessed.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import get_clock, to_ist
from app.core.config import get_settings
from app.db.models import IndexConstituent, Instrument, Regime, TechnicalSnapshot, candles_1d
from app.fundamentals.service import next_results, surveillance_flags
from app.portfolio.exposure import closes, correlation, latest_betas, stock_returns
from app.risk.charges import latest_schedule, leg_charges
from app.risk.engine import Holding, OrderRequest, PortfolioState


class UnknownSymbol(LookupError):
    pass


def instrument(db: Session, symbol: str) -> Instrument:
    inst = db.scalar(select(Instrument).where(Instrument.exchange == "NSE", Instrument.segment == "NSE",
                                              Instrument.tradingsymbol == symbol.upper()))
    if inst is None:
        raise UnknownSymbol(f"{symbol} is not an NSE equity in the instrument master")
    return inst


def enrich(db: Session, symbol: str, action: str, entry: float | None, stop: float | None, target: float | None,
           mode: str, strategy_id: str | None, held_tokens: list[int] | None = None, **overrides: Any) -> OrderRequest:
    inst = instrument(db, symbol)
    today = to_ist(get_clock().now()).date()
    snap = db.scalar(select(TechnicalSnapshot).where(TechnicalSnapshot.instrument_token == inst.instrument_token)
                     .order_by(TechnicalSnapshot.date.desc()).limit(1))
    hist = closes(db, inst.instrument_token, today - timedelta(days=200), today)
    vol_rows = db.execute(select(candles_1d.c.close, candles_1d.c.volume)
                          .where(candles_1d.c.instrument_token == inst.instrument_token)
                          .order_by(candles_1d.c.ts.desc()).limit(20)).all()
    med_vol = float(np.median([v for _, v in vol_rows])) if vol_rows else None
    med_val = float(np.median([c * v for c, v in vol_rows])) if vol_rows else None
    px = entry or (hist[-1][1] if hist else None)
    if px is None:
        raise UnknownSymbol(f"no price for {symbol}; pass an entry price or backfill daily candles")
    sector = db.scalar(select(IndexConstituent.industry).where(
        IndexConstituent.instrument_token == inst.instrument_token, IndexConstituent.valid_to.is_(None)).limit(1))
    regime = db.scalar(select(Regime).order_by(Regime.date.desc()).limit(1))
    state = None
    if strategy_id:
        from app.backtesting.service import current_state
        from app.strategies.registry import get

        state = current_state(db, strategy_id, get(strategy_id).spec.version)
    sched = latest_schedule(get_settings().charges_dir)
    cost_ps = float(leg_charges(sched, "delivery", "buy", 100, px).total
                    + leg_charges(sched, "delivery", "sell", 100, px).total) / 100
    corrs: dict[int, float] = {}
    mine = stock_returns(hist)
    for t in held_tokens or []:
        c = correlation(mine[-60:], stock_returns(closes(db, t, today - timedelta(days=200), today))[-60:])
        if c is not None:
            corrs[t] = c
    values = (snap.values if snap else {}) or {}
    results = next_results(db, inst.instrument_token, today)
    req: dict[str, Any] = {
        "instrument_token": inst.instrument_token, "symbol": inst.tradingsymbol, "action": action, "mode": mode,
        "entry": px, "stop": stop, "target": target, "strategy_id": strategy_id, "strategy_state": state,
        "atr": values.get("atr14"), "median_volume_20": med_vol, "median_traded_value_20": med_val,
        "lot_size": inst.lot_size, "tick_size": float(Decimal(inst.tick_size)), "est_cost_per_share": round(cost_ps, 4),
        "sector": sector, "betas": latest_betas(db, inst.instrument_token), "correlations": corrs,
        "regime_trend": regime.trend if regime else None, "regime_volatility": regime.volatility if regime else None,
        "data_fresh": bool(hist) and (today - hist[-1][0]).days <= 4, "signal_age_bars": 0,
        "days_to_results": results["trading_days"] if results else None,
        "surveillance_flags": surveillance_flags(db, inst.instrument_token, today),
    }
    req.update(overrides)
    return OrderRequest.model_validate(req)


def paper_portfolio_placeholder() -> PortfolioState:
    """Until the paper account exists (Phase 7): an empty portfolio with the agreed paper capital (decision D3)."""
    cap = get_settings().paper_capital
    return PortfolioState(capital=cap, available_cash=cap, equity_peak=cap)


def holdings_portfolio(
    db: Session, holdings: list[dict[str, Any]], cash: float
) -> tuple[PortfolioState, list[Holding]]:
    out: list[Holding] = []
    for h in holdings:
        qty = int(h.get("quantity", 0)) + int(h.get("t1_quantity", 0))
        if qty <= 0:
            continue
        inst = db.scalar(select(Instrument).where(Instrument.instrument_token == int(h["instrument_token"])))
        tok = inst.instrument_token if inst else int(h["instrument_token"])
        sector = db.scalar(select(IndexConstituent.industry).where(IndexConstituent.instrument_token == tok).limit(1))
        out.append(Holding(instrument_token=tok, qty=qty, price=float(h.get("last_price") or 0), sector=sector,
                           unrealized_pnl=float(h.get("pnl") or 0), betas=latest_betas(db, tok)))
    equity = cash + sum(p.qty * p.price for p in out)
    return PortfolioState(capital=max(equity, 1.0), available_cash=cash, equity_peak=max(equity, 1.0),
                          positions=out), out

