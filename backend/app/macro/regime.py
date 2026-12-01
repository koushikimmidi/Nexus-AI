"""Market Regime Engine v1 (deterministic rules, spec §10; ``regime-1.0``).

Dimensions
* trend      — NIFTY 50 close vs EMA50/EMA200 and EMA50 20-day slope
* volatility — India VIX percentile over the trailing 252 sessions
               (fallback: NIFTY 20-day realised vol percentile)
* breadth    — % of NIFTY 500 above its 50-DMA, and its 10-session change
* overlay    — global risk-on/off from US VIX, 20-day change in US 10Y yield and in the broad dollar index (FRED)

Every input is read point-in-time: candles up to the session close, FRED values with ``published_at`` <= as-of.
A missing input makes that dimension ``unknown``; it is never filled in. The narrative is a deterministic template
citing the inputs (an AI narrative may be layered on top in Phase 10, never replacing these numbers).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

import numpy as np
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock
from app.db.models import MarketBreadth, Regime, candles_1d
from app.indicators import core as ind
from app.macro.store import series_as_of
from app.market_data.universe import index_tokens

RULE_VERSION = "regime-1.0"
TRENDS = ("strong_bullish", "weak_bullish", "sideways", "weak_bearish", "strong_bearish")


def classify_trend(close: float, ema50: float, ema200: float, slope50_pct: float) -> str:
    if close > ema50 > ema200 and slope50_pct > 0:
        return "strong_bullish"
    if close < ema50 < ema200 and slope50_pct < 0:
        return "strong_bearish"
    if abs(close / ema200 - 1) < 0.02 and abs(slope50_pct) < 0.5:
        return "sideways"
    return "weak_bullish" if close > ema200 else "weak_bearish"


def percentile_rank(window: np.ndarray, value: float) -> float:
    return float((window < value).mean() * 100)


def classify_volatility(pct: float) -> str:
    if pct < 25:
        return "low"
    if pct < 75:
        return "normal"
    if pct < 95:
        return "high"
    return "extreme"


def classify_breadth(pct_above_50: float | None, change_10: float | None) -> str:
    if pct_above_50 is None:
        return "unknown"
    if pct_above_50 >= 60:
        return "broad"
    if change_10 is not None and change_10 <= -10:
        return "deteriorating"
    return "narrow"


def classify_overlay(us_vix: float | None, us10y_chg_bp: float | None, usd_chg_pct: float | None) -> str:
    if us_vix is None or us10y_chg_bp is None or usd_chg_pct is None:
        return "unknown"
    if us_vix > 25 or us10y_chg_bp >= 25 or usd_chg_pct >= 2:
        return "risk_off"
    if us_vix < 18 and us10y_chg_bp <= 0 and usd_chg_pct <= 0:
        return "risk_on"
    return "neutral"


def risk_multiplier(trend: str, volatility: str) -> float:
    """docs/RISK_RULES.md T02 (proposed defaults; the Risk Engine owns the final value)."""
    if volatility == "extreme":
        return 0.0
    m = 1.0
    if trend in ("sideways", "weak_bearish", "strong_bearish"):
        m = min(m, 0.5)
    if volatility == "high":
        m = min(m, 0.75)
    return m


@dataclass
class RegimeResult:
    date: date
    trend: str
    volatility: str
    breadth: str
    overlay: str
    risk_multiplier: float
    inputs: dict[str, Any]
    narrative: str


def narrative(r: RegimeResult) -> str:
    i = r.inputs
    parts = [f"Trend {r.trend.replace('_', ' ')}: NIFTY 50 {i.get('nifty_close')} vs EMA50 {i.get('ema50')} / "
             f"EMA200 {i.get('ema200')}, EMA50 20-day slope {i.get('ema50_slope20_pct')}%."]
    if r.volatility != "unknown":
        parts.append(f"Volatility {r.volatility}: {i.get('vol_source')} at the {i.get('vol_percentile')}th "
                     "percentile of the last 252 sessions.")
    else:
        parts.append("Volatility unknown (no India VIX or NIFTY history).")
    parts.append(f"Breadth {r.breadth}: {i.get('pct_above_50dma')}% of NIFTY 500 above 50-DMA "
                 f"(10-session change {i.get('breadth_change_10')})." if r.breadth != "unknown"
                 else "Breadth unknown (no breadth data).")
    if r.overlay != "unknown":
        parts.append(f"Global overlay {r.overlay.replace('_', ' ')}: US VIX {i.get('us_vix')}, US 10Y 20-day "
                     f"change {i.get('us10y_chg_bp')} bp, broad USD 20-day change {i.get('usd_chg_pct')}%.")
    else:
        parts.append("Global overlay unknown (FRED data missing).")
    parts.append(f"Suggested risk multiplier {r.risk_multiplier} (Risk Engine has final authority).")
    return " ".join(parts)


def _r(x: float | None, nd: int = 2) -> float | None:
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), nd)


def compute_regime(
    d: date,
    nifty: list[tuple[date, float]],
    india_vix: list[tuple[date, float]],
    breadth_pct50: dict[date, float],
    us_vix: list[tuple[date, float | None]],
    us10y: list[tuple[date, float | None]],
    usd: list[tuple[date, float | None]],
) -> RegimeResult | None:
    """Pure: all inputs must already be restricted to what was known at the session close of ``d``."""
    nifty = [x for x in nifty if x[0] <= d]
    if len(nifty) < 210 or nifty[-1][0] != d:
        return None
    c = np.array([x[1] for x in nifty])
    e50, e200 = ind.ema(c, 50), ind.ema(c, 200)
    slope = ind.slope_pct(e50, 20)
    trend = classify_trend(c[-1], e50[-1], e200[-1], slope[-1])
    inputs: dict[str, Any] = {"nifty_close": _r(c[-1]), "ema50": _r(e50[-1]), "ema200": _r(e200[-1]),
                              "ema50_slope20_pct": _r(slope[-1], 3)}

    vix = np.array([x[1] for x in india_vix if x[0] <= d])
    if vix.size >= 120 and india_vix and [x for x in india_vix if x[0] <= d][-1][0] == d:
        pct = percentile_rank(vix[-252:], vix[-1])
        inputs.update(vol_source=f"India VIX {vix[-1]:.2f}", vol_percentile=round(pct))
    else:
        hv = ind.hist_vol(c, 20)
        hv = hv[~np.isnan(hv)]
        if hv.size >= 120:
            pct = percentile_rank(hv[-252:], hv[-1])
            inputs.update(vol_source=f"NIFTY 20d realised vol {100 * hv[-1]:.1f}%", vol_percentile=round(pct))
        else:
            pct = None
    volatility = classify_volatility(pct) if pct is not None else "unknown"

    b_dates = sorted(x for x in breadth_pct50 if x <= d)
    now_b = breadth_pct50.get(d)
    prev_b = breadth_pct50[b_dates[-11]] if len(b_dates) >= 11 and now_b is not None else None
    chg = None if now_b is None or prev_b is None else now_b - prev_b
    inputs.update(pct_above_50dma=_r(now_b, 1), breadth_change_10=_r(chg, 1))
    breadth = classify_breadth(now_b, chg)

    def last_and_change(series: list[tuple[date, float | None]], days: int) -> tuple[float | None, float | None]:
        vals = [(dd, v) for dd, v in series if v is not None and dd <= d]
        if not vals:
            return None, None
        last_d, last_v = vals[-1]
        if (d - last_d).days > 10:
            return None, None  # too old to describe "now"
        ref = [v for dd, v in vals if dd <= last_d - timedelta(days=days)]
        return last_v, (last_v - ref[-1]) if ref else None

    uv, _ = last_and_change(us_vix, 28)
    y, ychg = last_and_change(us10y, 28)
    dx, dxchg = last_and_change(usd, 28)
    usd_pct = None if dx is None or dxchg is None else 100 * dxchg / (dx - dxchg)
    inputs.update(us_vix=_r(uv), us10y=_r(y), us10y_chg_bp=_r(None if ychg is None else ychg * 100, 0),
                  usd_chg_pct=_r(usd_pct))
    overlay = classify_overlay(uv, None if ychg is None else ychg * 100, usd_pct)

    res = RegimeResult(d, trend, volatility, breadth, overlay, risk_multiplier(trend, volatility), inputs, "")
    res.narrative = narrative(res)
    return res


# ---------------------------------------------------------------- DB


def _closes(db: Session, token: int, since: date) -> list[tuple[date, float]]:
    rows = db.execute(select(candles_1d.c.ts, candles_1d.c.close).where(
        candles_1d.c.instrument_token == token, candles_1d.c.ts >= datetime.combine(since, time(), IST)
    ).order_by(candles_1d.c.ts)).all()
    return [(ts.astimezone(IST).date(), float(cl)) for ts, cl in rows]


def run(db: Session, start: date, end: date, universe: str) -> int:
    toks = index_tokens(db, ["NIFTY 50", "INDIA VIX"])
    if "NIFTY 50" not in toks:
        return 0
    since = start - timedelta(days=800)
    nifty = _closes(db, toks["NIFTY 50"], since)
    vix = _closes(db, toks["INDIA VIX"], since) if "INDIA VIX" in toks else []
    breadth = {r.date: r.pct_above_50dma for r in db.scalars(select(MarketBreadth).where(
        MarketBreadth.universe == universe, MarketBreadth.date >= since)) if r.pct_above_50dma is not None}
    now = get_clock().now()
    n = 0
    for d, _ in nifty:
        if d < start or d > end:
            continue
        as_of = datetime.combine(d, time(15, 30), IST)
        fred = {sid: series_as_of(db, sid, d - timedelta(days=60), d, as_of) for sid in ("VIXCLS", "DGS10", "DTWEXBGS")}
        r = compute_regime(d, nifty, vix, breadth, fred["VIXCLS"], fred["DGS10"], fred["DTWEXBGS"])
        if r is None:
            continue
        values = {"date": d, "trend": r.trend, "volatility": r.volatility, "breadth": r.breadth, "overlay": r.overlay,
                  "risk_multiplier": r.risk_multiplier, "inputs": r.inputs, "narrative": r.narrative,
                  "rule_version": RULE_VERSION, "published_at": as_of, "computed_at": now}
        stmt = insert(Regime).values(**values)
        db.execute(stmt.on_conflict_do_update(index_elements=["date"],
                                              set_={k: stmt.excluded[k] for k in values if k != "date"}))
        n += 1
    return n
