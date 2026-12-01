"""Paper trading desk: bar processing, protective exits, end-of-day management (spec §27, §29).

Runs without any LLM. Every order — including stop/target exits — goes Risk Engine → signed decision → Execution →
broker, so paper exercises the same path live will (spec §6).

No market orders (NSE algo rule, compliance item 6): stops are SL (stop-limit) orders and scheduled exits are
marketable LIMIT orders, each priced ``exit_limit_band_pct`` beyond the reference price. A stop or scheduled exit
that the market has moved through without filling is cancelled and re-priced from the latest close, at most
``exit_max_reprices`` times a day; after that a high-priority alert asks for manual action.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta
from typing import Any

from redis import Redis
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.brokers.fills import Bar, slippage
from app.brokers.paper import PaperBroker, equity, get_account, positions, protective_trigger, settle
from app.core.clock import IST, get_clock, to_ist
from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models import EquitySnapshot, JournalEntry, OrderIntent, PaperPosition, candles_1d, candles_intraday
from app.execution import killswitch
from app.execution.engine import ExecutionRefused, RateLimiter, submit
from app.execution.states import transition
from app.notifications import alerts
from app.portfolio import paper_state
from app.risk import config as rcfg
from app.risk import service as risk_service
from app.risk.charges import latest_schedule
from app.risk.engine import OrderRequest

log = get_logger("desk")
TICK = 0.05


def tick_floor(price: float, tick: float = TICK) -> float:
    """Round down to the exchange tick (a sell limit rounded down stays marketable)."""
    return round(max(tick, math.floor(price / tick + 1e-9) * tick), 2)


class Desk:
    def __init__(self, db: Session, r: Redis) -> None:
        s = get_settings()
        self.db = db
        self.broker = PaperBroker(latest_schedule(s.charges_dir))
        self.limiter = RateLimiter(r)
        self.key = risk_service.key()
        self.acct = get_account(db, s.paper_capital)
        self.band = s.exit_limit_band_pct / 100
        self.max_reprices = s.exit_max_reprices

    # ---------------------------------------------------------------- helpers
    def _median_tv(self, token: int) -> float | None:
        rows = self.db.execute(select(candles_1d.c.close, candles_1d.c.volume)
                               .where(candles_1d.c.instrument_token == token)
                               .order_by(candles_1d.c.ts.desc()).limit(20)).all()
        return sorted(c * v for c, v in rows)[len(rows) // 2] if rows else None

    def sell_limit(self, ref: float) -> float:
        """Marketable sell limit: ``ref`` minus the exit band, on the tick grid."""
        return tick_floor(ref * (1 - self.band))

    def _exit(
        self, pos: PaperPosition, reason: str, order_type: str, limit: float, trigger: float | None, bar: Bar
    ) -> OrderIntent | None:
        req = OrderRequest(
            instrument_token=pos.instrument_token, symbol=pos.symbol, action="FULL_EXIT", mode="PAPER",
            order_type=order_type, entry=limit, requested_qty=pos.qty, strategy_id=pos.strategy_id,
        )
        record = risk_service.decide(self.db, req, paper_state.build(self.db, self.acct, self.limiter), "paper")
        if not record["approved"]:
            log.error("desk.exit_rejected", symbol=pos.symbol, reasons=record["reasons"])
            alerts.enqueue(self.db, "risk_breach", f"Exit for {pos.symbol} was rejected by the Risk Engine: "
                           f"{'; '.join(record['reasons'])}", priority="high", dedup_key=f"exitrej:{pos.symbol}")
            return None
        try:
            intent = submit(self.db, self.broker, self.limiter, self.key, record, self.acct.id, to_ist(bar.ts).date(),
                            order_type=order_type, limit_price=limit, trigger_price=trigger, reason=reason)
        except ExecutionRefused as exc:
            log.error("desk.exit_refused", symbol=pos.symbol, error=str(exc))
            return None
        pos.pending_exit = None
        return intent

    # ---------------------------------------------------------------- bar processing
    def process_bar(self, token: int, bar: Bar) -> list[str]:
        events: list[str] = []
        slip = slippage(self._median_tv(token))
        day = to_ist(bar.ts).date()
        for open_it in self.db.scalars(select(OrderIntent).where(
                OrderIntent.account_id == self.acct.id, OrderIntent.instrument_token == token,
                OrderIntent.state.in_(("OPEN", "PARTIAL")), OrderIntent.valid_for_date == day)
                .order_by(OrderIntent.created_at)):
            f = self.broker.try_fill(self.db, self.acct, open_it, bar, slip)
            if f is not None:
                events.append(f"fill {open_it.side} {f.qty} {open_it.symbol} @ {f.price}")
                alerts.trade_fill(self.db, open_it, f.qty, f.price)
        self.db.flush()
        pos = self.db.get(PaperPosition, (self.acct.id, token))
        if pos is None:
            return events
        pos.last_price = bar.close
        pos.high_watermark, pos.low_watermark = max(pos.high_watermark, bar.high), min(pos.low_watermark, bar.low)
        open_exit = self._open_exit(token)
        if open_exit is not None:
            if self._needs_reprice(open_exit, bar):
                new = self._reprice(open_exit, pos, bar)  # rests from the next bar (priced off this bar's close)
                if new is not None:
                    events.append(f"reprice {new.reason} {new.qty} {new.symbol} limit {new.limit_price}")
            return events
        if pos.pending_exit:
            it = self._exit(pos, pos.pending_exit, "LIMIT", self.sell_limit(bar.open), None, bar)
        else:
            trig = protective_trigger(pos, bar)
            if trig is None:
                return events
            reason, otype, price = trig
            if otype == "SL":
                it = self._exit(pos, reason, "SL", self.sell_limit(price), price, bar)
            else:
                it = self._exit(pos, reason, otype, price, None, bar)
        if it is not None:
            f = self.broker.try_fill(self.db, self.acct, it, bar, slip)
            if f is not None:
                events.append(f"exit {it.reason} {f.qty} {it.symbol} @ {f.price}")
                alerts.trade_fill(self.db, it, f.qty, f.price)
        return events

    def _open_exit(self, token: int) -> OrderIntent | None:
        return self.db.scalar(select(OrderIntent).where(
            OrderIntent.account_id == self.acct.id, OrderIntent.instrument_token == token, OrderIntent.side == "SELL",
            OrderIntent.state.in_(("OPEN", "PARTIAL"))).order_by(OrderIntent.created_at.desc()).limit(1))

    @staticmethod
    def _needs_reprice(it: OrderIntent, bar: Bar) -> bool:
        """A stop/scheduled sell the whole bar traded below (so it could not fill). Targets are never chased."""
        return it.reason != "target" and it.limit_price is not None and bar.high < it.limit_price

    def _reprice(self, it: OrderIntent, pos: PaperPosition, bar: Bar) -> OrderIntent | None:
        day = to_ist(bar.ts).date()
        done = self.db.scalar(select(func.count()).select_from(OrderIntent).where(
            OrderIntent.account_id == self.acct.id, OrderIntent.instrument_token == it.instrument_token,
            OrderIntent.side == "SELL", OrderIntent.state == "CANCELLED", OrderIntent.valid_for_date == day)) or 0
        if done >= self.max_reprices:
            alerts.enqueue(self.db, "risk_breach",
                           f"Exit for {pos.symbol} ({it.reason}) is still unfilled after {done} re-prices: limit "
                           f"₹{it.limit_price}, last ₹{bar.close}. Act manually.", priority="high",
                           dedup_key=f"exitstuck:{pos.symbol}:{day}", window_minutes=720)
            return None
        reason = it.reason or "exit"
        self.broker.cancel(self.db, it, f"repriced: market traded below the limit {it.limit_price}")
        self.db.flush()
        return self._exit(pos, reason, "LIMIT", self.sell_limit(bar.close), None, bar)

    def active_tokens(self, day: date) -> set[int]:
        toks = {p.instrument_token for p in positions(self.db, self.acct.id)}
        toks |= set(self.db.scalars(select(OrderIntent.instrument_token).where(
            OrderIntent.account_id == self.acct.id, OrderIntent.state.in_(("OPEN", "PARTIAL")),
            OrderIntent.valid_for_date == day)))
        return toks

    def start_session(self, day: date) -> None:
        last = self.acct.last_processed_at
        if last is None or to_ist(last).date() < day:
            settle(self.acct)  # T+1: yesterday's sale proceeds become spendable

    def run_intraday(self) -> int:
        now = get_clock().now()
        day = to_ist(now).date()
        self.start_session(day)
        since = max(self.acct.last_processed_at or datetime.combine(day, time(9, 0), IST),
                    datetime.combine(day, time(9, 0), IST))
        n = 0
        latest = since
        for tok in sorted(self.active_tokens(day)):
            rows = self.db.execute(select(candles_intraday).where(
                candles_intraday.c.instrument_token == tok, candles_intraday.c.interval == "minute",
                candles_intraday.c.ts >= since).order_by(candles_intraday.c.ts)).all()
            prev = None
            for r in rows:
                bar_end = r.ts + timedelta(minutes=1)
                if bar_end > now:
                    break
                self.process_bar(tok, Bar(r.ts, r.open, r.high, r.low, r.close, r.volume, prev))
                prev = r.close
                latest = max(latest, bar_end)
                n += 1
        self.acct.last_processed_at = latest
        self.db.commit()
        return n

    # ---------------------------------------------------------------- end of day
    def end_of_day(self, day: date) -> dict[str, Any]:
        from app.decision.signals import manage_positions

        self.start_session(day)
        summary: dict[str, Any] = {"daily_bar_fills": 0, "expired": 0}
        day_start = datetime.combine(day, time(0), IST)
        for tok in sorted(self.active_tokens(day)):
            had_minute = self.db.scalar(select(candles_intraday.c.ts).where(
                candles_intraday.c.instrument_token == tok, candles_intraday.c.interval == "minute",
                candles_intraday.c.ts >= day_start).limit(1)) is not None
            if had_minute and (self.acct.last_processed_at or day_start) >= datetime.combine(day, time(15, 29), IST):
                continue
            rows = self.db.execute(select(candles_1d).where(candles_1d.c.instrument_token == tok)
                                   .order_by(candles_1d.c.ts.desc()).limit(2)).all()
            if not rows or to_ist(rows[0].ts).date() != day:
                continue
            prev = rows[1].close if len(rows) > 1 else None
            r = rows[0]
            summary["daily_bar_fills"] += len(self.process_bar(tok, Bar(r.ts, r.open, r.high, r.low, r.close,
                                                                        r.volume, prev)))
        for it in self.db.scalars(select(OrderIntent).where(OrderIntent.account_id == self.acct.id,
                                                            OrderIntent.state.in_(("OPEN", "PARTIAL")),
                                                            OrderIntent.valid_for_date <= day)):
            transition(self.db, it, "EXPIRED", reason="day order not filled")
            summary["expired"] += 1
        summary.update(manage_positions(self, day))
        eq, pv = equity(self.db, self.acct)
        self.acct.equity_peak = max(self.acct.equity_peak, eq)
        realized = sum(j.net_pnl for j in self.db.scalars(select(JournalEntry).where(
            JournalEntry.account_id == self.acct.id)))
        snap = self.db.get(EquitySnapshot, (self.acct.id, day))
        if snap is None:
            snap = EquitySnapshot(account_id=self.acct.id, date=day, cash=0, positions_value=0, equity=0,
                                  realized_pnl=0, created_at=get_clock().now())
            self.db.add(snap)
        snap.cash, snap.positions_value, snap.equity, snap.realized_pnl = (
            round(self.acct.cash + self.acct.unsettled_cash, 2), round(pv, 2), round(eq, 2), round(realized, 2))
        _, cfg = rcfg.active(self.db)
        pf = paper_state.build(self.db, self.acct, self.limiter)
        dd = 100 * (1 - eq / self.acct.equity_peak)
        if not killswitch.is_engaged(self.db) and (dd >= cfg.max_drawdown_pct or
                                                   100 * pf.month_pnl / pf.capital <= -cfg.max_monthly_loss_pct):
            killswitch.engage(self.db, "auto", "system", f"L03/L04 breached (drawdown {dd:.2f}%)")
            alerts.enqueue(self.db, "kill_switch", f"Kill switch ENGAGED automatically: drawdown {dd:.2f}% or "
                           "monthly loss limit breached. New entries blocked.", priority="high")
        summary.update(equity=round(eq, 2), drawdown_pct=round(dd, 3), positions=len(positions(self.db, self.acct.id)))
        alerts.enqueue(self.db, "daily_pnl", alerts.daily_summary(day, eq, self.acct.starting_capital, summary),
                       dedup_key=f"daily:{day.isoformat()}")
        self.db.commit()
        log.info("desk.eod", day=day.isoformat(), **summary)
        return summary


def next_session(day: date) -> date:
    """Next weekday; the trading calendar refines this when available (holidays simply expire orders unfilled)."""
    from app.core.calendar import CalendarUnavailable, TradingCalendar

    try:
        return TradingCalendar.load_dir(get_settings().calendar_dir).next_trading_day(day)
    except CalendarUnavailable:
        d = day + timedelta(days=1)
        while d.weekday() >= 5:
            d += timedelta(days=1)
        return d

