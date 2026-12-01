"""Risk configuration (docs/RISK_RULES.md). Versioned, append-only, changed only by your authenticated action.

Defaults below are exactly the proposed defaults in RISK_RULES.md (approved as part of Phase 0). No agent and no code
path other than the TOTP-gated settings endpoint writes a new version.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import log as audit
from app.core.clock import get_clock
from app.db.models import RiskConfigVersion


class RegimeMultipliers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    normal: float = Field(1.0, ge=0, le=1)
    high_volatility: float = Field(0.75, ge=0, le=1)
    sideways: float = Field(0.5, ge=0, le=1)
    bearish: float = Field(0.5, ge=0, le=1)
    extreme_volatility: float = Field(0.0, ge=0, le=1)


class RiskConfig(BaseModel):
    """All limits are percentages of current capital (equity) unless stated."""

    model_config = ConfigDict(extra="forbid")

    # per-trade
    risk_per_trade_pct: float = Field(0.5, gt=0, le=2.0)                     # T01
    regime_multipliers: RegimeMultipliers = RegimeMultipliers()             # T02
    max_allocation_pct: float = Field(10.0, gt=0, le=50)                    # T03
    min_reward_risk: float = Field(1.5, ge=0.5, le=10)                      # T04
    min_stop_atr: float = Field(0.5, ge=0, le=5)                            # T05
    max_spread_pct: float = Field(0.3, gt=0, le=5)                          # T06
    liquidity_pct_of_median_volume: float = Field(1.0, gt=0, le=10)         # T07
    min_median_traded_value_cr: float = Field(5.0, ge=0, le=1000)           # T08
    min_circuit_headroom_pct: float = Field(2.0, ge=0, le=20)               # T09
    max_signal_age_bars: int = Field(1, ge=0, le=5)                         # T11
    slippage_allowance_pct: float = Field(0.15, ge=0, le=2)                 # sizing
    # portfolio
    max_open_positions: int = Field(8, ge=1, le=50)                         # P01
    max_sector_pct: float = Field(25.0, gt=0, le=100)                       # P02
    max_theme_pct: float = Field(30.0, gt=0, le=100)                        # P03
    correlation_threshold: float = Field(0.7, gt=0, le=1)                   # P04
    max_correlated_cluster_pct: float = Field(30.0, gt=0, le=100)           # P04
    max_factor_exposure: float = Field(0.25, gt=0, le=5)                    # P05 (|Σ value·β| / capital)
    max_gross_exposure_pct: float = Field(100.0, gt=0, le=100)              # P06 (no leverage)
    max_open_risk_pct: float = Field(3.0, gt=0, le=20)                      # P08
    # loss limits
    max_daily_loss_pct: float = Field(1.5, gt=0, le=20)                     # L01
    max_weekly_loss_pct: float = Field(3.0, gt=0, le=30)                    # L02
    max_monthly_loss_pct: float = Field(6.0, gt=0, le=50)                   # L03
    max_drawdown_pct: float = Field(10.0, gt=0, le=60)                      # L04
    max_consecutive_losses: int = Field(5, ge=1, le=50)                     # L05
    # events
    results_blackout_days: int = Field(3, ge=0, le=15)                      # E01
    macro_event_risk_multiplier: float = Field(0.5, ge=0, le=1)             # E02
    expiry_day_intraday_multiplier: float = Field(0.5, ge=0, le=1)          # E03
    # market / execution
    max_orders_per_second: int = Field(5, ge=1, le=9)                       # M04 (hard ceiling < SEBI 10 OPS)
    max_orders_per_minute: int = Field(200, ge=1, le=399)                   # M04
    max_orders_per_day: int = Field(1000, ge=1, le=4999)                    # M04
    max_modifications_per_order: int = Field(10, ge=1, le=24)               # M05
    decision_ttl_seconds: int = Field(60, ge=5, le=600)
    # live profile (Phase 15, your decision 2026-12-01). Applies only in ASSISTED/AUTO, where the STRICTER of these
    # and the general limits above is used. The capital cap has no default: live entries are refused until you set it.
    live_capital_cap_inr: float | None = Field(None, gt=0, le=100_000_000)  # X01
    live_risk_per_trade_pct: float = Field(0.25, gt=0, le=2.0)              # T01 (live)
    live_max_open_positions: int = Field(3, ge=1, le=50)                    # P01 (live)
    live_max_entries_per_day: int = Field(2, ge=1, le=50)                   # X02
    live_max_daily_loss_pct: float = Field(1.0, gt=0, le=20)                # L01 (live)
    live_max_weekly_loss_pct: float = Field(2.0, gt=0, le=30)               # L02 (live)
    live_max_drawdown_pct: float = Field(5.0, gt=0, le=60)                  # L04 (live)
    # AUTO (Phase 16, your decision 2026-12-01): tighter again for automatic entries
    auto_max_entries_per_day: int = Field(1, ge=1, le=50)                   # X02 (AUTO)
    auto_max_open_positions: int = Field(2, ge=1, le=50)                    # P01 (AUTO)

    def for_mode(self, mode: str) -> RiskConfig:
        """The limits that apply in ``mode``: unchanged for PAPER; the stricter of general and live in ASSISTED; and in
        AUTO additionally the AUTO entry and position caps."""
        if mode not in ("ASSISTED", "AUTO"):
            return self
        auto = mode == "AUTO"
        positions = min(self.max_open_positions, self.live_max_open_positions)
        return self.model_copy(update={
            "risk_per_trade_pct": min(self.risk_per_trade_pct, self.live_risk_per_trade_pct),
            "max_open_positions": min(positions, self.auto_max_open_positions) if auto else positions,
            "live_max_entries_per_day": (min(self.live_max_entries_per_day, self.auto_max_entries_per_day) if auto
                                         else self.live_max_entries_per_day),
            "max_daily_loss_pct": min(self.max_daily_loss_pct, self.live_max_daily_loss_pct),
            "max_weekly_loss_pct": min(self.max_weekly_loss_pct, self.live_max_weekly_loss_pct),
            "max_drawdown_pct": min(self.max_drawdown_pct, self.live_max_drawdown_pct),
        })


DEFAULT = RiskConfig()


def active(db: Session) -> tuple[int, RiskConfig]:
    """Latest version; seeds v1 with the documented defaults on first use."""
    row = db.scalar(select(RiskConfigVersion).order_by(RiskConfigVersion.version.desc()).limit(1))
    if row is None:
        row = RiskConfigVersion(version=1, config=DEFAULT.model_dump(), created_at=get_clock().now(),
                                created_by="system", reason="initial defaults from docs/RISK_RULES.md (Phase 0)")
        db.add(row)
        db.flush()
    return row.version, RiskConfig.model_validate(row.config)


def diff(old: RiskConfig, new: RiskConfig) -> dict[str, dict[str, Any]]:
    a, b = old.model_dump(), new.model_dump()
    out: dict[str, dict[str, Any]] = {}
    for k in a:
        if a[k] != b[k]:
            out[k] = {"from": a[k], "to": b[k]}
    return out


def save_new_version(db: Session, new: RiskConfig, actor: str, reason: str, mode: str) -> int:
    ver, cur = active(db)
    changes = diff(cur, new)
    if not changes:
        raise ValueError("no changes")
    row = RiskConfigVersion(version=ver + 1, config=new.model_dump(), created_at=get_clock().now(),
                            created_by=actor, reason=reason)
    db.add(row)
    audit.append(db, actor=actor, action="risk_config_changed", entity="risk_config", entity_id=str(ver + 1),
                 mode=mode, before={"version": ver}, after={"version": ver + 1, "changes": changes, "reason": reason})
    return ver + 1
