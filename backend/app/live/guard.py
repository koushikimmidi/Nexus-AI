"""Live loss guard (your decision 2026-12-01): breaching ANY live loss limit (daily, weekly, monthly, drawdown) switches
the system back to PAPER at once, expires pending entry approvals and cancels open live entry orders. Open positions
keep their GTT protection; exits stay possible. Going back to ASSISTED needs you (TOTP) and the live gates again.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers.zerodha import ZerodhaBroker
from app.core.mode import Mode, change_mode, current_mode
from app.db.models import OrderIntent
from app.execution.engine import ENTRY_ACTIONS
from app.live import approvals
from app.notifications import alerts
from app.risk.config import RiskConfig
from app.risk.engine import PortfolioState


def breaches(pf: PortfolioState, cfg: RiskConfig) -> list[str]:
    eff = cfg.for_mode("ASSISTED")
    cap = min(pf.capital, cfg.live_capital_cap_inr) if cfg.live_capital_cap_inr else pf.capital
    out: list[str] = []
    for name, pnl, limit in (("daily", pf.day_pnl, eff.max_daily_loss_pct),
                             ("weekly", pf.week_pnl, eff.max_weekly_loss_pct),
                             ("monthly", pf.month_pnl, eff.max_monthly_loss_pct)):
        pct = 100 * pnl / cap
        if pct <= -limit:
            out.append(f"{name} loss {pct:.2f}% (limit −{limit}%)")
    dd = 100 * (1 - pf.capital / pf.equity_peak) if pf.equity_peak > 0 else 0.0
    if dd >= eff.max_drawdown_pct:
        out.append(f"drawdown {dd:.2f}% (limit {eff.max_drawdown_pct}%)")
    return out


def enforce(db: Session, pf: PortfolioState, cfg: RiskConfig, broker: ZerodhaBroker | None) -> list[str]:
    if current_mode(db) not in (Mode.ASSISTED, Mode.AUTO):
        return []
    found = breaches(pf, cfg)
    if not found:
        return []
    reason = "live loss limit breached: " + "; ".join(found)
    change_mode(db, Mode.PAPER, actor="system:live_guard", reason=reason)
    approvals.expire_all_entries(db, reason)
    if broker is not None:
        for it in db.scalars(select(OrderIntent).where(OrderIntent.broker == broker.name, OrderIntent.state.in_(
                ("OPEN", "PARTIAL")), OrderIntent.action.in_(tuple(ENTRY_ACTIONS)))):
            broker.cancel(db, it, reason)
    alerts.enqueue(db, "risk_breach", f"Switched to PAPER: {reason}. Open positions keep their GTT protection.",
                   priority="high", dedup_key=f"liveguard:{'|'.join(found)}", window_minutes=720)
    return found
