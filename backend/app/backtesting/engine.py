"""Event-driven daily backtester (``bt-1.0``).

Fill model (docs/ASSUMPTIONS.md, conservative by design)
* Signals use the CLOSED bar t; entries fill at bar t+1 OPEN × (1 + slippage). An entry is skipped if the open gaps
  more than ``max_gap_atr`` ATRs above the signal close, or opens at/below the stop.
* Stops: if a bar OPENS through the stop the exit fills at the open (gap-through); otherwise at the stop. Both less
  slippage. Targets fill at the target price (limit). If stop and target are both touched in one bar → stop first.
* Close-of-bar exits (strategy rule, time stop) fill at the next open × (1 − slippage).
* Circuit lock: a bar with high == low that closed below the previous close cannot be sold that day.
* Data end: if an instrument's data stops before the test ends (delisting/suspension), the position is closed at its
  last close and flagged ``data_end``.
* Slippage: 5 bps for instruments with 20-day median traded value ≥ ₹100 Cr, else 15 bps.
* Sizing (spec §24): risk = equity × risk_pct; qty = floor(risk / (|entry − stop| + est. per-share costs)), capped by
  max allocation, liquidity (≤ ``liquidity_pct`` of 20-day median volume), available cash and max open positions.
* Costs: the verified Zerodha delivery schedule (app.risk.charges), per leg, DP charge on sells.

Reproducibility: inputs are hashed (``data_hash``), outputs are hashed (``result_hash``); same inputs + params + seed →
identical result hash (tested).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import numpy as np

from app.indicators.core import Arr
from app.quant import stats
from app.risk.charges import ChargeSchedule, leg_charges
from app.risk.sizing import SizingInput, size
from app.strategies.base import Entry, PositionView, Strategy
from app.technical.engine import Bars

ENGINE_VERSION = "bt-1.0"


@dataclass(frozen=True)
class BacktestConfig:
    start: date
    end: date
    capital: float = 200_000.0
    risk_pct: float = 0.5
    max_positions: int = 8
    max_alloc_pct: float = 10.0
    liquidity_pct: float = 1.0
    max_gap_atr: float = 1.0
    min_median_traded_value_cr: float = 5.0
    seed: int = 0


@dataclass
class Trade:
    instrument_token: int
    symbol: str
    entry_date: date
    entry_price: float
    exit_date: date
    exit_price: float
    qty: int
    initial_stop: float
    target: float | None
    exit_reason: str
    gross_pnl: float
    charges: float
    net_pnl: float
    r_multiple: float
    mae_r: float
    mfe_r: float
    bars_held: int


@dataclass
class BacktestResult:
    config: dict[str, Any]
    strategy: dict[str, Any]
    trades: list[Trade]
    equity_dates: list[date]
    equity: list[float]
    metrics: dict[str, Any]
    bias_flags: list[str]
    skipped: dict[str, int]
    data_hash: str
    result_hash: str
    engine_version: str = ENGINE_VERSION


@dataclass
class _Pos:
    token: int
    qty: int
    entry_date: date
    entry_price: float
    stop: float
    target: float | None
    initial_risk: float
    entry_charges: float
    view: PositionView
    low_seen: float
    high_seen: float
    pending_exit: str | None = None


@dataclass
class _Pending:
    token: int
    entry: Entry
    signal_i: int
    signal_close: float
    atr: float


def data_hash(data: dict[int, Bars]) -> str:
    h = hashlib.sha256()
    for tok in sorted(data):
        b = data[tok]
        h.update(str(tok).encode())
        h.update(",".join(d.isoformat() for d in b.dates).encode())
        for arr in (b.open, b.high, b.low, b.close, b.volume):
            h.update(np.ascontiguousarray(arr, dtype=np.float64).tobytes())
    return h.hexdigest()


def _atr(b: Bars, i: int, n: int = 14) -> float:
    lo = max(1, i - n + 1)
    if i < n:
        return math.nan
    prev = b.close[lo - 1 : i]
    h, low = b.high[lo : i + 1], b.low[lo : i + 1]
    tr = np.maximum(h - low, np.maximum(np.abs(h - prev), np.abs(low - prev)))
    return float(tr.mean())


def _median_volume(b: Bars, i: int, n: int = 20) -> float:
    return float(np.median(b.volume[max(0, i - n + 1) : i + 1])) if i >= 0 else 0.0


def run_backtest(
    data: dict[int, Bars],
    symbols: dict[int, str],
    strategy: Strategy,
    cfg: BacktestConfig,
    schedule: ChargeSchedule,
    membership: Callable[[date], set[int]] | None = None,
    membership_point_in_time: bool = False,
) -> BacktestResult:
    prep: dict[int, dict[str, Arr]] = {t: strategy.prepare(b) for t, b in data.items()}
    index: dict[int, dict[date, int]] = {t: {d: i for i, d in enumerate(b.dates)} for t, b in data.items()}
    last_date = {t: b.dates[-1] for t, b in data.items() if len(b)}
    days = sorted({d for b in data.values() for d in b.dates if cfg.start <= d <= cfg.end})

    cash = cfg.capital
    positions: dict[int, _Pos] = {}
    pending: list[_Pending] = []
    trades: list[Trade] = []
    equity_dates: list[date] = []
    equity: list[float] = []
    skipped: dict[str, int] = {}
    last_close: dict[int, float] = {}

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    def slip(tok: int, i: int) -> float:
        b = data[tok]
        mtv = float(np.median((b.close * b.volume)[max(0, i - 19) : i + 1]))
        return 0.0005 if mtv >= 1e9 else 0.0015

    def close_position(p: _Pos, d: date, price: float, reason: str) -> None:
        nonlocal cash
        sell = leg_charges(schedule, "delivery", "sell", p.qty, price).total
        gross = (price - p.entry_price) * p.qty
        charges = p.entry_charges + float(sell)
        net = gross - charges
        risk_amt = p.initial_risk * p.qty
        cash += price * p.qty - float(sell)
        trades.append(Trade(
            p.token, symbols.get(p.token, str(p.token)), p.entry_date, round(p.entry_price, 4), d, round(price, 4),
            p.qty, round(p.entry_price - p.initial_risk, 4), p.target, reason, round(gross, 2), round(charges, 2),
            round(net, 2), round(net / risk_amt, 4) if risk_amt else 0.0,
            round((p.low_seen - p.entry_price) / p.initial_risk, 4),
            round((p.high_seen - p.entry_price) / p.initial_risk, 4),
            p.view.bars_held,
        ))
        positions.pop(p.token, None)

    def equity_now() -> float:
        return cash + sum(p.qty * last_close.get(p.token, p.entry_price) for p in positions.values())

    for d in days:
        eq_open = equity_now()
        # ---- A. orders at the open
        for p in list(positions.values()):
            i = index[p.token].get(d)
            if i is None or p.pending_exit is None:
                continue
            b = data[p.token]
            if b.high[i] == b.low[i] and i > 0 and b.close[i] < b.close[i - 1]:
                skip("exit_blocked_circuit")
                continue
            close_position(p, d, b.open[i] * (1 - slip(p.token, i)), p.pending_exit)
        todays = pending
        pending = []
        for pe in todays:
            tok = pe.token
            i = index[tok].get(d)
            if i is None or tok in positions:
                skip("entry_no_bar")
                continue
            b = data[tok]
            o = b.open[i]
            if not math.isnan(pe.atr) and o > pe.signal_close + cfg.max_gap_atr * pe.atr:
                skip("entry_gap_too_large")
                continue
            fill = o * (1 + slip(tok, i))
            if fill <= pe.entry.stop:
                skip("entry_below_stop")
                continue
            if len(positions) >= cfg.max_positions:
                skip("entry_max_positions")
                continue
            per_share_cost = float(leg_charges(schedule, "delivery", "buy", 100, fill).total) / 100 * 2
            risk_ps = fill - pe.entry.stop
            # Same sizing code as the Risk Engine (app.risk.sizing); slippage is already inside `fill`.
            sized = size(SizingInput(
                eq_open, cfg.risk_pct, 1.0, fill, pe.entry.stop, per_share_cost, 0.0, 1,
                {"allocation": eq_open * cfg.max_alloc_pct / 100, "cash": cash / (1 + per_share_cost / 2 / fill)},
                {"liquidity": math.floor(_median_volume(b, pe.signal_i) * cfg.liquidity_pct / 100)},
            ))
            qty = sized.qty
            if qty > 0 and fill * qty + float(leg_charges(schedule, "delivery", "buy", qty, fill).total) > cash:
                qty -= 1  # charges pushed the purchase just over available cash
            if qty <= 0:
                skip("entry_size_zero")
                continue
            charges = float(leg_charges(schedule, "delivery", "buy", qty, fill).total)
            cash -= fill * qty + charges
            positions[tok] = _Pos(tok, qty, d, fill, pe.entry.stop, pe.entry.target, risk_ps, charges,
                                  PositionView(i, fill, pe.entry.stop, pe.entry.target, risk_ps, 0, fill), fill, fill)

        # ---- B. intrabar stops and targets
        for p in list(positions.values()):
            i = index[p.token].get(d)
            if i is None:
                continue
            b = data[p.token]
            p.low_seen, p.high_seen = min(p.low_seen, b.low[i]), max(p.high_seen, b.high[i])
            locked = b.high[i] == b.low[i] and i > 0 and b.close[i] < b.close[i - 1]
            s = slip(p.token, i)
            entered_today = p.entry_date == d
            if not entered_today and b.open[i] <= p.stop:
                if locked:
                    skip("stop_blocked_circuit")
                    continue
                close_position(p, d, b.open[i] * (1 - s), "stop_gap")
            elif b.low[i] <= p.stop:
                if locked:
                    skip("stop_blocked_circuit")
                    continue
                close_position(p, d, p.stop * (1 - s), "stop")
            elif p.target is not None and b.high[i] >= p.target:
                close_position(p, d, p.target, "target")

        # ---- C. close-of-bar management
        for p in list(positions.values()):
            i = index[p.token].get(d)
            if i is None:
                continue
            b = data[p.token]
            last_close[p.token] = float(b.close[i])
            p.view.bars_held += 1
            p.view.highest_close = max(p.view.highest_close, float(b.close[i]))
            if last_date[p.token] == d and d < cfg.end:
                close_position(p, d, float(b.close[i]) * (1 - slip(p.token, i)), "data_end")
                continue
            reason = strategy.exit(prep[p.token], i, b, p.view)
            if reason is None and p.view.bars_held >= strategy.time_stop:
                reason = "time_stop"
            if reason:
                p.pending_exit = reason
            new_stop = strategy.trail(prep[p.token], i, b, p.view)
            if new_stop is not None and new_stop > p.stop and new_stop < b.close[i]:
                p.stop = new_stop
                p.view.stop = new_stop

        # ---- D. signals on today's close
        universe = membership(d) if membership else set(data)
        cands: list[tuple[float, int, _Pending]] = []
        for tok in sorted(universe):
            if tok in positions or tok not in data:
                continue
            i = index[tok].get(d)
            if i is None:
                continue
            b = data[tok]
            last_close[tok] = float(b.close[i])
            mtv_cr = float(np.median((b.close * b.volume)[max(0, i - 19) : i + 1])) / 1e7
            e = strategy.entry(prep[tok], i, b)
            if e is None:
                continue
            if mtv_cr < max(cfg.min_median_traded_value_cr, strategy.spec.min_median_traded_value_cr):
                skip("signal_illiquid")
                continue
            if d == days[-1]:
                skip("signal_on_last_day")
                continue
            cands.append((-e.strength, tok, _Pending(tok, e, i, float(b.close[i]), _atr(b, i))))
        pending = [c[2] for c in sorted(cands, key=lambda c: (c[0], c[1]))]

        equity_dates.append(d)
        equity.append(round(equity_now(), 2))

    for p in list(positions.values()):
        b = data[p.token]
        i = max(k for dd, k in index[p.token].items() if dd <= cfg.end)
        close_position(p, b.dates[i], float(b.close[i]), "end_of_test")

    bias = ["SURVIVORSHIP_BIASED"] if not membership_point_in_time else []
    if not any(last_date[t] < cfg.end for t in data if t in last_date):
        bias.append("NO_DELISTED_INSTRUMENTS_IN_DATA")
    metrics = compute_metrics(trades, equity, strategy.spec.min_sample, cfg.seed)
    cfg_d = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in asdict(cfg).items()}
    strat_d = {"id": strategy.spec.id, "version": strategy.spec.version, "params": strategy.p}
    payload = json.dumps({"trades": [asdict(t) for t in trades], "equity": equity}, default=str, sort_keys=True)
    return BacktestResult(cfg_d, strat_d, trades, equity_dates, equity, metrics, bias, skipped, data_hash(data),
                          hashlib.sha256(payload.encode()).hexdigest())


def compute_metrics(trades: list[Trade], equity: list[float], min_sample: int, seed: int) -> dict[str, Any]:
    eq = np.asarray(equity, dtype=float)
    rets = (eq[1:] / eq[:-1] - 1) if eq.size > 1 else np.array([])
    mdd, mdd_len = stats.max_drawdown(eq) if eq.size else (0.0, 0)
    out: dict[str, Any] = {
        "trades": len(trades),
        "net_pnl": round(sum(t.net_pnl for t in trades), 2),
        "total_charges": round(sum(t.charges for t in trades), 2),
        "total_return_pct": round(100 * (eq[-1] / eq[0] - 1), 3) if eq.size > 1 else 0.0,
        "cagr_pct": round(100 * stats.cagr(eq), 3) if eq.size > 1 else None,
        "max_drawdown_pct": round(100 * mdd, 3),
        "max_drawdown_days": mdd_len,
        "sharpe": _r(stats.sharpe(rets)),
        "sortino": _r(stats.sortino(rets)),
        "exposure_days": int(sum(t.bars_held for t in trades)),
    }
    out["calmar"] = _r((out["cagr_pct"] or 0) / out["max_drawdown_pct"]) if out["max_drawdown_pct"] else None
    if trades:
        ts = stats.trade_stats([t.r_multiple for t in trades], [t.net_pnl for t in trades], min_sample, seed)
        out.update({
            "win_rate": _iv(ts.win_rate), "expectancy_r": _iv(ts.expectancy_r), "avg_win_r": _r(ts.avg_win_r),
            "avg_loss_r": _r(ts.avg_loss_r), "profit_factor": _r(ts.profit_factor),
            "p_value_expectancy": _r(ts.p_value_expectancy), "max_consecutive_losses": ts.max_consecutive_losses,
            "sample_status": ts.sample_status,
            "exit_reasons": {r: sum(1 for t in trades if t.exit_reason == r)
                             for r in sorted({t.exit_reason for t in trades})},
        })
        skew, kurt = stats.moments(rets)
        sr_pp = float(rets.mean() / rets.std(ddof=1)) if rets.size > 2 and rets.std(ddof=1) > 1e-12 else math.nan
        out["psr_vs_zero"] = _r(stats.probabilistic_sharpe(sr_pp, int(rets.size), skew, kurt))
        out["recovery_factor"] = _r(out["net_pnl"] / (out["max_drawdown_pct"] / 100 * float(eq.max()))) if mdd else None
    else:
        out["sample_status"] = "INSUFFICIENT_SAMPLE"
    return out


def _r(x: float | Decimal | None, nd: int = 4) -> float | None:
    if x is None:
        return None
    f = float(x)
    return None if math.isnan(f) or math.isinf(f) else round(f, nd)


def _iv(iv: stats.Interval) -> dict[str, float | int | None]:
    return {"estimate": _r(iv.estimate), "lo": _r(iv.lo), "hi": _r(iv.hi), "n": iv.n}


__all__ = ["BacktestConfig", "BacktestResult", "Trade", "data_hash", "run_backtest"]
