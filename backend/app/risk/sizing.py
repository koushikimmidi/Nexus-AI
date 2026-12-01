"""Deterministic position sizing (docs/RISK_RULES.md §7) — shared by the Risk Engine and the backtester.

Every cap can only *reduce* the quantity; the binding cap is reported. Property-tested invariants:
``qty × per_share_risk ≤ risk_amount`` and ``qty × entry ≤ every value cap``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class SizingInput:
    capital: float
    risk_pct: float
    multiplier: float
    entry: float
    stop: float
    est_cost_per_share: float
    slippage_allowance_pct: float
    lot_size: int = 1
    value_caps: dict[str, float] = field(default_factory=dict)  # name → max rupee value (e.g. allocation, cash)
    qty_caps: dict[str, int] = field(default_factory=dict)  # name → max quantity (e.g. liquidity)


@dataclass(frozen=True)
class SizingResult:
    qty: int
    risk_amount: float
    per_share_risk: float
    uncapped_qty: int
    binding: str  # which constraint set the final quantity ("risk" if none of the caps)
    steps: list[tuple[str, int]]


def size(inp: SizingInput) -> SizingResult:
    risk_amount = max(0.0, inp.capital * inp.risk_pct / 100 * inp.multiplier)
    per_share = abs(inp.entry - inp.stop) + inp.est_cost_per_share + inp.entry * inp.slippage_allowance_pct / 100
    qty = math.floor(risk_amount / per_share) if per_share > 0 else 0
    steps = [("risk", qty)]
    uncapped, binding = qty, "risk"
    for name, cap in sorted(inp.value_caps.items()):
        limit = math.floor(max(cap, 0.0) / inp.entry) if inp.entry > 0 else 0
        if limit < qty:
            qty, binding = limit, name
        steps.append((name, qty))
    for name, cap_q in sorted(inp.qty_caps.items()):
        if max(cap_q, 0) < qty:
            qty, binding = max(cap_q, 0), name
        steps.append((name, qty))
    lot = max(inp.lot_size, 1)
    lotted = (qty // lot) * lot
    if lotted < qty:
        qty, binding = lotted, "lot_size"
        steps.append(("lot_size", qty))
    return SizingResult(qty, risk_amount, per_share, uncapped, binding, steps)
