"""Strategy plugin contract.

A strategy is deterministic and **causal**: ``prepare`` builds indicator arrays from bars (each value at i uses only
bars <= i) and every rule looks at index ``i`` = the last *closed* bar. Orders created from a signal on bar i are
filled by the backtester/broker at bar i+1's open. The look-ahead harness (app.backtesting.bias) re-runs rules on
truncated data and fails any strategy whose decisions change.

States (spec §20): DRAFT → BACKTESTED → OOS_VALIDATED → PAPER_TRADING → PAPER_VALIDATED → LIVE_ELIGIBLE → LIVE →
DEGRADED → RETIRED. New strategies start as DRAFT; transitions require evidence and your explicit action.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar

from app.indicators.core import Arr
from app.technical.engine import Bars

STATES = ("DRAFT", "BACKTESTED", "OOS_VALIDATED", "PAPER_TRADING", "PAPER_VALIDATED", "LIVE_ELIGIBLE", "LIVE",
          "DEGRADED", "RETIRED")


@dataclass(frozen=True)
class ParamSpec:
    default: float
    lo: float
    hi: float
    description: str
    integer: bool = False


@dataclass(frozen=True)
class StrategySpec:
    id: str
    name: str
    version: str
    hypothesis: str
    timeframe: str
    direction: str
    params: dict[str, ParamSpec]
    entry_rules: str
    exit_rules: str
    stop_rule: str
    target_rule: str
    trailing_rule: str
    regime_suitability: dict[str, str]
    min_median_traded_value_cr: float = 5.0
    event_blackout: str = "no new entry within 3 trading days before results (enforced by the Risk Engine, Phase 6)"
    min_sample: int = 100


@dataclass(frozen=True)
class Entry:
    stop: float
    target: float | None
    reason: str
    strength: float = 0.0  # used only to order simultaneous signals deterministically


@dataclass
class PositionView:
    entry_index: int
    entry_price: float
    stop: float
    target: float | None
    initial_risk: float
    bars_held: int = 0
    highest_close: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)


class Strategy(ABC):
    spec: ClassVar[StrategySpec]

    def __init__(self, **params: float) -> None:
        unknown = set(params) - set(self.spec.params)
        if unknown:
            raise ValueError(f"unknown params for {self.spec.id}: {sorted(unknown)}")
        self.p: dict[str, float] = {}
        for name, ps in self.spec.params.items():
            v = float(params.get(name, ps.default))
            if not ps.lo <= v <= ps.hi:
                raise ValueError(f"{self.spec.id}.{name}={v} outside allowed range [{ps.lo}, {ps.hi}]")
            self.p[name] = round(v) if ps.integer else v

    @property
    def time_stop(self) -> int:
        return int(self.p.get("time_stop_bars", 20))

    @abstractmethod
    def prepare(self, bars: Bars) -> dict[str, Arr]: ...

    @abstractmethod
    def entry(self, x: dict[str, Arr], i: int, bars: Bars) -> Entry | None: ...

    def exit(self, x: dict[str, Arr], i: int, bars: Bars, pos: PositionView) -> str | None:
        """Close-of-bar exit rule (executed next open). Stops/targets/time stops are handled by the engine."""
        return None

    def trail(self, x: dict[str, Arr], i: int, bars: Bars, pos: PositionView) -> float | None:
        """New stop level (the engine only ever tightens a stop, never widens it)."""
        return None


REGISTRY: dict[str, type[Strategy]] = {}


def register(cls: type[Strategy]) -> type[Strategy]:
    if cls.spec.id in REGISTRY:
        raise ValueError(f"duplicate strategy id {cls.spec.id}")
    REGISTRY[cls.spec.id] = cls
    return cls


def spec_dict(spec: StrategySpec) -> dict[str, Any]:
    return {
        "id": spec.id, "name": spec.name, "version": spec.version, "hypothesis": spec.hypothesis,
        "timeframe": spec.timeframe, "direction": spec.direction,
        "params": {k: {"default": v.default, "lo": v.lo, "hi": v.hi, "description": v.description,
                       "integer": v.integer} for k, v in spec.params.items()},
        "entry_rules": spec.entry_rules, "exit_rules": spec.exit_rules, "stop_rule": spec.stop_rule,
        "target_rule": spec.target_rule, "trailing_rule": spec.trailing_rule,
        "regime_suitability": spec.regime_suitability, "min_median_traded_value_cr": spec.min_median_traded_value_cr,
        "event_blackout": spec.event_blackout, "min_sample": spec.min_sample,
    }
