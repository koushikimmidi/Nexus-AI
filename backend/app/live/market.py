"""Live market inputs for approvals and exits: last price, spread and circuit band from a Kite quote."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.brokers.kite.gateway import KiteError, KiteGateway


@dataclass(frozen=True)
class LiveQuote:
    last_price: float
    spread_pct: float | None
    circuit_lower: float | None
    circuit_upper: float | None


def parse_quote(q: dict[str, Any]) -> LiveQuote | None:
    lp = q.get("last_price")
    if not lp:
        return None
    spread = None
    depth = q.get("depth") or {}
    buy, sell = (depth.get("buy") or [{}])[0], (depth.get("sell") or [{}])[0]
    bid, ask = float(buy.get("price") or 0), float(sell.get("price") or 0)
    if bid > 0 and ask > 0 and ask >= bid:
        spread = round(100 * (ask - bid) / ((ask + bid) / 2), 4)
    lo, hi = q.get("lower_circuit_limit"), q.get("upper_circuit_limit")
    return LiveQuote(float(lp), spread, float(lo) if lo else None, float(hi) if hi else None)


def quote(gw: KiteGateway, symbol: str, exchange: str = "NSE") -> LiveQuote | None:
    key = f"{exchange}:{symbol}"
    try:
        data = gw.quote([key])
    except KiteError:
        return None
    q = data.get(key)
    return parse_quote(q) if q else None
