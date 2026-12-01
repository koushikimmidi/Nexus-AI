"""Live desk (Phase 15): order-book sync → positions → broker-side GTT protection → authorised exits. No LLM.

* Entry fills create/extend a ``live_positions`` row; every position is protected at Zerodha by one GTT (two-leg OCO
  stop + target, or single-leg stop), re-sized/re-priced whenever the quantity or stop changes. GTT legs are LIMIT
  orders: the stop leg sells at the stop minus the exit band (no market orders, compliance item 6).
* A triggered GTT's order is followed by its order id (it carries no NEXUS tag) and its trades close the position.
  If a GTT is refused, fails or disappears, NEXUS alerts and re-protects; if the price is already through the stop it
  exits at once with a marketable LIMIT (protective — the stop was approved by you with the entry).
* ``pending_exit`` means an exit is authorised (approved exit, kill-switch flatten, failed protection): the GTT is
  deleted first (so it can't also sell), then a marketable LIMIT sell goes Risk → Execution → Zerodha. An unfilled
  exit is cancelled and re-priced from the last price up to ``exit_max_reprices`` times a day, then alerts and the GTT
  protection is restored.
* Scheduled exits (strategy rule, time stop) are NOT executed here: they go to the approval queue (assisted mode).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from redis import Redis
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brokers.kite.gateway import KiteError, KiteGateway
from app.brokers.kite.orders import KiteOrderRejected, KiteOrderUncertain
from app.brokers.zerodha import LIVE_ACCOUNT_ID, NewFill, ZerodhaBroker, kite_state
from app.core.calendar import TradingCalendar
from app.core.clock import IST, get_clock, to_ist
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models import LivePosition, LiveTrade, OrderIntent
from app.execution.engine import ExecutionRefused, submit
from app.live import reconcile
from app.live import state as live_state
from app.monitoring.desk import tick_floor
from app.notifications import alerts
from app.risk import config as rcfg
from app.risk import service as risk_service
from app.risk.engine import OrderRequest

log = get_logger("live_desk")
OPEN = ("CREATED", "UNKNOWN", "OPEN", "PARTIAL")
REPRICE_AFTER = timedelta(minutes=1)


class LiveDesk:
    def __init__(self, db: Session, r: Redis, broker: ZerodhaBroker, gw: KiteGateway) -> None:
        s = get_settings()
        self.db, self.broker, self.gw = db, broker, gw
        self.band = s.exit_limit_band_pct / 100
        self.max_reprices = s.exit_max_reprices
        self.recon_age = s.live_reconcile_max_age_minutes
        self.limiter = live_state.live_limiter(r)
        self.key = risk_service.key()

    # ---------------------------------------------------------------- helpers
    def sell_limit(self, ref: float) -> float:
        return tick_floor(ref * (1 - self.band))

    def portfolio(self, broker_cash: float | None = None, auto_armed: bool = False) -> Any:
        """Live PortfolioState. ``auto_armed`` is only passed True by the AUTO approver, after checking it."""
        _, cfg = rcfg.active(self.db)
        armed = False
        if auto_armed:
            from app.live import auto

            armed = auto.armed_today(self.db)
        return live_state.build(self.db, cfg, broker_cash, self.limiter, reconcile.is_clean(self.db, self.recon_age),
                                armed)

    def _open_sell(self, token: int) -> OrderIntent | None:
        return self.db.scalar(select(OrderIntent).where(
            OrderIntent.broker == self.broker.name, OrderIntent.instrument_token == token, OrderIntent.side == "SELL",
            OrderIntent.state.in_(OPEN)).order_by(OrderIntent.created_at.desc()).limit(1))

    def prices(self, symbols: list[str]) -> dict[str, float]:
        if not symbols:
            return {}
        try:
            data = self.gw.ltp([f"NSE:{s}" for s in symbols])
        except KiteError as exc:
            log.warning("live.ltp_failed", error=str(exc))
            return {}
        return {k.split(":", 1)[1]: float(v["last_price"]) for k, v in data.items() if v.get("last_price")}

    # ---------------------------------------------------------------- fills → positions
    def apply_fill(self, f: NewFill, reason: str | None) -> None:
        db = self.db
        pos = db.get(LivePosition, f.instrument_token)
        now = get_clock().now()
        if f.side == "BUY":
            it = f.intent
            if pos is None:
                pos = LivePosition(instrument_token=f.instrument_token, symbol=f.symbol, qty=f.qty, avg_price=f.price,
                                   stop=it.stop if it else None, initial_stop=it.stop if it else None,
                                   target=it.target if it else None, strategy_id=it.strategy_id if it else None,
                                   signal_id=it.signal_id if it else None, opened_at=f.ts, entry_charges=f.charges,
                                   bars_held=0, high_watermark=f.price, low_watermark=f.price, last_price=f.price,
                                   updated_at=now)
                db.add(pos)
            else:
                pos.avg_price = (pos.avg_price * pos.qty + f.price * f.qty) / (pos.qty + f.qty)
                pos.qty += f.qty
                pos.entry_charges += f.charges
                pos.updated_at = now
            db.flush()
            alerts.enqueue(db, "fill", f"LIVE BUY {f.symbol}: {f.qty} @ ₹{f.price:,.2f}",
                           dedup_key=f"livefill:{f.broker_order_id}:{f.qty}:{f.ts.isoformat()}")
            return
        if pos is None:
            alerts.enqueue(db, "risk_breach", f"LIVE SELL fill for {f.symbol} ({f.qty} @ ₹{f.price}) but NEXUS has no "
                           "position: check Zerodha", priority="high", dedup_key=f"orphansell:{f.broker_order_id}")
            return
        q = min(f.qty, pos.qty)
        entry_part = pos.entry_charges * q / pos.qty
        gross = (f.price - pos.avg_price) * q
        charges = entry_part + f.charges
        risk_ps = pos.avg_price - pos.initial_stop if pos.initial_stop else None
        db.add(LiveTrade(instrument_token=pos.instrument_token, symbol=pos.symbol, strategy_id=pos.strategy_id,
                         signal_id=pos.signal_id, opened_at=pos.opened_at, closed_at=f.ts, qty=q,
                         entry_price=pos.avg_price, exit_price=f.price, initial_stop=pos.initial_stop,
                         exit_reason=(reason or "exit")[:32], gross_pnl=round(gross, 2), charges=round(charges, 2),
                         net_pnl=round(gross - charges, 2),
                         r_multiple=round((gross - charges) / (risk_ps * q), 4) if risk_ps and risk_ps > 0 else None))
        pos.entry_charges -= entry_part
        pos.qty -= q
        pos.updated_at = now
        alerts.enqueue(db, "fill", f"LIVE SELL {f.symbol}: {q} @ ₹{f.price:,.2f} ({reason or 'exit'}), net "
                       f"₹{gross - charges:,.2f}", dedup_key=f"livefill:{f.broker_order_id}:{f.qty}:{f.ts.isoformat()}")
        if pos.qty <= 0:
            db.delete(pos)
        db.flush()

    # ---------------------------------------------------------------- broker-side protection
    def ensure_protection(self, pos: LivePosition) -> None:
        if pos.pending_exit or self._open_sell(pos.instrument_token) is not None or pos.qty <= 0:
            return
        if pos.stop is None:
            alerts.enqueue(self.db, "risk_breach", f"LIVE {pos.symbol} has no stop: protect it in Kite now",
                           priority="high", dedup_key=f"nostop:{pos.symbol}")
            return
        want = (pos.qty, pos.stop, pos.target)
        if pos.gtt_trigger_id is not None and (pos.gtt_qty, pos.gtt_stop, pos.gtt_target) == want:
            return
        lp = pos.last_price or pos.avg_price
        if lp <= pos.stop:
            self.start_exit(pos, "stop", self.sell_limit(lp))
            return
        kw: dict[str, Any] = dict(symbol=pos.symbol, qty=pos.qty, last_price=lp, stop_trigger=pos.stop,
                                  stop_limit=self.sell_limit(pos.stop),
                                  target_trigger=pos.target if pos.target and pos.target > lp else None,
                                  target_limit=pos.target if pos.target and pos.target > lp else None)
        try:
            if pos.gtt_trigger_id is not None:
                self.broker.orders.modify_gtt(pos.gtt_trigger_id, **kw)
            else:
                pos.gtt_trigger_id = self.broker.orders.place_gtt(**kw)
            pos.gtt_qty, pos.gtt_stop, pos.gtt_target = want
        except (KiteOrderRejected, ValueError) as exc:
            alerts.enqueue(self.db, "risk_breach", f"LIVE {pos.symbol}: Zerodha refused the protective GTT ({exc}). "
                           "Protect the position in Kite now.", priority="high", dedup_key=f"gttrej:{pos.symbol}",
                           window_minutes=30)
        except (KiteOrderUncertain, KiteError) as exc:
            alerts.enqueue(self.db, "risk_breach", f"LIVE {pos.symbol}: GTT request outcome unknown ({exc}); check "
                           "Kite → GTT for duplicates", priority="high", dedup_key=f"gttunk:{pos.symbol}",
                           window_minutes=30)

    def check_gtt(self, pos: LivePosition) -> str | None:
        """Follow the position's GTT. Returns its status (None if it has none)."""
        if pos.gtt_trigger_id is None:
            return None
        try:
            g = self.broker.orders.gtt(pos.gtt_trigger_id)
        except KiteError:
            return "unknown"
        st = str(g.get("status"))
        if st == "active":
            return st
        if st == "triggered":
            legs = g.get("orders") or []
            two_leg = g.get("type") == "two-leg" or len(legs) == 2
            for idx, leg in enumerate(legs):
                orr = ((leg.get("result") or {}).get("order_result")) or {}
                oid = str(orr.get("order_id") or "")
                reason = "target" if two_leg and idx == 1 else "stop"
                if oid:
                    for f in self.broker.gtt_order_fills(self.db, oid, pos.instrument_token, pos.symbol):
                        self.apply_fill(f, reason)
                    still = self.db.get(LivePosition, pos.instrument_token)
                    o = self.broker.order_status(oid)
                    if still is not None and o is not None and kite_state(
                            str(o.get("status")), int(o.get("filled_quantity") or 0),
                            int(o.get("quantity") or 0)) in ("CANCELLED", "REJECTED"):
                        self._protection_failed(still, f"GTT {reason} order {o.get('status')}")
                    return st
                if leg.get("result") and (orr.get("status") in ("failed", "rejected") or orr.get("rejection_reason")):
                    self._protection_failed(pos, f"GTT {reason} order failed: {orr.get('rejection_reason')}")
                    return st
            return st
        alerts.enqueue(self.db, "risk_breach", f"LIVE {pos.symbol}: GTT {pos.gtt_trigger_id} is {st}; re-protecting",
                       priority="high", dedup_key=f"gttgone:{pos.gtt_trigger_id}")
        pos.gtt_trigger_id, pos.gtt_qty, pos.gtt_stop, pos.gtt_target = None, None, None, None
        return "gone"

    def _protection_failed(self, pos: LivePosition, why: str) -> None:
        alerts.enqueue(self.db, "risk_breach", f"LIVE {pos.symbol}: {why}. Exiting with a marketable limit.",
                       priority="high", dedup_key=f"protfail:{pos.symbol}:{why[:40]}")
        pos.gtt_trigger_id, pos.gtt_qty, pos.gtt_stop, pos.gtt_target = None, None, None, None
        pos.pending_exit = "stop"

    # ---------------------------------------------------------------- authorised exits
    def start_exit(self, pos: LivePosition, reason: str, limit: float) -> OrderIntent | None:
        if pos.gtt_trigger_id is not None:
            try:
                self.broker.orders.delete_gtt(pos.gtt_trigger_id)
            except KiteOrderRejected:
                if self.check_gtt(pos) == "triggered":
                    return None  # Zerodha is already selling via the GTT
            except (KiteOrderUncertain, KiteError):
                return None  # try again next cycle
            pos.gtt_trigger_id, pos.gtt_qty, pos.gtt_stop, pos.gtt_target = None, None, None, None
        pos.pending_exit = reason[:32]
        req = OrderRequest(instrument_token=pos.instrument_token, symbol=pos.symbol, action="FULL_EXIT",
                           mode="ASSISTED", order_type="LIMIT", entry=limit, requested_qty=pos.qty,
                           strategy_id=pos.strategy_id)
        record = risk_service.decide(self.db, req, self.portfolio(), "live")
        if not record["approved"]:
            alerts.enqueue(self.db, "risk_breach", f"LIVE exit for {pos.symbol} rejected by the Risk Engine: "
                           f"{'; '.join(record['reasons'])}", priority="high", dedup_key=f"liveexitrej:{pos.symbol}")
            return None
        try:
            return submit(self.db, self.broker, self.limiter, self.key, record, LIVE_ACCOUNT_ID,
                          to_ist(get_clock().now()).date(), "LIMIT", limit, reason=reason[:32])
        except ExecutionRefused as exc:
            log.error("live.exit_refused", symbol=pos.symbol, error=str(exc))
            return None

    def _cancelled_today(self, token: int) -> int:
        start = datetime.combine(to_ist(get_clock().now()).date(), datetime.min.time(), IST)
        return int(self.db.scalar(select(func.count()).select_from(OrderIntent).where(
            OrderIntent.broker == self.broker.name, OrderIntent.instrument_token == token, OrderIntent.side == "SELL",
            OrderIntent.state == "CANCELLED", OrderIntent.created_at >= start)) or 0)

    def manage_exit(self, pos: LivePosition, lp: float | None) -> None:
        it = self._open_sell(pos.instrument_token)
        now = get_clock().now()
        if it is not None:
            if (lp is not None and it.limit_price is not None and lp < it.limit_price
                    and now - it.created_at >= REPRICE_AFTER):
                self.broker.cancel(self.db, it, f"repriced: last ₹{lp} below the limit ₹{it.limit_price}")
            return
        if lp is None:
            return
        if self._cancelled_today(pos.instrument_token) > self.max_reprices:
            alerts.enqueue(self.db, "risk_breach", f"LIVE exit for {pos.symbol} ({pos.pending_exit}) still unfilled "
                           f"after {self.max_reprices} re-prices (last ₹{lp}). Act manually; GTT protection restored.",
                           priority="high", dedup_key=f"liveexitstuck:{pos.symbol}:{to_ist(now).date()}",
                           window_minutes=720)
            pos.pending_exit = None
            self.ensure_protection(pos)
            return
        self.start_exit(pos, pos.pending_exit or "exit", self.sell_limit(lp))

    # ---------------------------------------------------------------- the cycle
    def run_cycle(self) -> dict[str, Any]:
        out: dict[str, Any] = {"fills": 0, "positions": 0}
        for f in self.broker.sync(self.db):
            self.apply_fill(f, f.intent.reason if f.intent and f.side == "SELL" else None)
            out["fills"] += 1
        positions = list(self.db.scalars(select(LivePosition)))
        px = self.prices([p.symbol for p in positions])
        for pos in positions:
            lp = px.get(pos.symbol)
            if lp is not None:
                pos.last_price = lp
                pos.high_watermark = max(pos.high_watermark or lp, lp)
                pos.low_watermark = min(pos.low_watermark or lp, lp)
            st = self.check_gtt(pos)
            if self.db.get(LivePosition, pos.instrument_token) is None:
                continue  # closed by GTT fills
            if pos.pending_exit:
                self.manage_exit(pos, lp)
            elif st in (None, "active", "gone"):
                self.ensure_protection(pos)
        out["positions"] = len(list(self.db.scalars(select(LivePosition))))
        return out


def is_live_session(cal: TradingCalendar | None, now: datetime) -> bool:
    if cal is None:
        return False
    try:
        return cal.is_market_open(now)
    except Exception:
        return False
