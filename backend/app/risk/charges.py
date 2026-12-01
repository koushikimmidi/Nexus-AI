"""Versioned transaction-charges calculator (spec §24 "Charges model"; docs/RISK_RULES.md §6).

Values come only from ``config/charges/*.yaml`` (source URL + verification date inside). All money arithmetic uses
``Decimal``. Shared by the backtester, paper broker and Risk Engine so every path prices trades identically.
No AI imports (import-linter contract).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

Product = Literal["delivery", "intraday"]
Side = Literal["buy", "sell"]
CRORE = Decimal(10_000_000)
PAISE = Decimal("0.01")


class Brokerage(BaseModel):
    type: Literal["zero", "pct_capped"]
    pct: Decimal = Decimal(0)
    cap: Decimal = Decimal(0)


class ProductRates(BaseModel):
    brokerage: Brokerage
    stt_buy_pct: Decimal
    stt_sell_pct: Decimal
    exchange_txn_pct: Decimal
    stamp_buy_pct: Decimal
    dp_per_scrip_sell_incl_gst: Decimal


class ChargeSchedule(BaseModel):
    version: str
    source_url: str
    verified_on: date
    gst_pct: Decimal
    sebi_per_crore: Decimal
    ipft_per_crore: Decimal
    delivery: ProductRates
    intraday: ProductRates


@dataclass(frozen=True)
class Charges:
    brokerage: Decimal
    stt: Decimal
    exchange_txn: Decimal
    sebi: Decimal
    ipft: Decimal
    stamp: Decimal
    gst: Decimal
    dp: Decimal
    schedule_version: str

    @property
    def total(self) -> Decimal:
        return (self.brokerage + self.stt + self.exchange_txn + self.sebi + self.ipft + self.stamp + self.gst
                + self.dp).quantize(PAISE, ROUND_HALF_UP)

    def as_dict(self) -> dict[str, str]:
        d = {k: str(getattr(self, k).quantize(PAISE, ROUND_HALF_UP)) for k in
             ("brokerage", "stt", "exchange_txn", "sebi", "ipft", "stamp", "gst", "dp")}
        return {**d, "total": str(self.total), "schedule_version": self.schedule_version}


def load_schedule(path: Path) -> ChargeSchedule:
    return ChargeSchedule.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


@lru_cache
def latest_schedule(directory: Path) -> ChargeSchedule:
    files = sorted(directory.glob("zerodha_*.yaml"))
    if not files:
        raise FileNotFoundError(f"no charge schedule in {directory}")
    return load_schedule(files[-1])


def leg_charges(schedule: ChargeSchedule, product: Product, side: Side, qty: int, price: Decimal | float,
                dp_applies: bool = True) -> Charges:
    """Charges for one executed order (one leg). ``dp_applies``: first delivery sell of that scrip on that day."""
    if qty <= 0:
        raise ValueError("qty must be positive")
    r: ProductRates = getattr(schedule, product)
    turnover = Decimal(qty) * Decimal(str(price))
    pct = Decimal("0.01")
    brokerage = Decimal(0) if r.brokerage.type == "zero" else min(turnover * r.brokerage.pct * pct, r.brokerage.cap)
    stt = turnover * (r.stt_buy_pct if side == "buy" else r.stt_sell_pct) * pct
    txn = turnover * r.exchange_txn_pct * pct
    sebi = turnover * schedule.sebi_per_crore / CRORE
    ipft = turnover * schedule.ipft_per_crore / CRORE
    stamp = turnover * r.stamp_buy_pct * pct if side == "buy" else Decimal(0)
    gst = (brokerage + sebi + txn + ipft) * schedule.gst_pct * pct
    dp = r.dp_per_scrip_sell_incl_gst if (side == "sell" and dp_applies) else Decimal(0)
    return Charges(brokerage, stt, txn, sebi, ipft, stamp, gst, dp, schedule.version)


def round_trip(schedule: ChargeSchedule, product: Product, qty: int, entry: float, exit_: float) -> Decimal:
    buy = leg_charges(schedule, product, "buy", qty, entry).total
    return buy + leg_charges(schedule, product, "sell", qty, exit_).total
