"""Paper broker: simulated exchange + account ledger on real market bars (spec §27).

Ledger rules
* Buys debit cash (price × qty + charges) immediately.
* Sells credit ``unsettled_cash``; charges are debited at once. Unsettled cash becomes spendable at the start of the
  next trading session (T+1, RISK_RULES M03).
* DP charge applies to the first sell of a scrip on a given day.
* Every fill is an append-only ``fills`` row; every closing fill writes a journal entry with R-multiple, MAE/MFE.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.brokers.fills import FILL_MODEL, Bar, capacity, fill_price
from app.core.clock import IST, get_clock, to_ist
from app.db.models import Fill, JournalEntry, OrderIntent, PaperAccount, PaperPosition
from app.execution.states import transition
from app.risk.charges import ChargeSchedule, leg_charges

ACCOUNT_NAME = "paper-main"


def get_account(db: Session, starting_capital: float) -> PaperAccount:
    acct = db.scalar(select(PaperAccount).where(PaperAccount.name == ACCOUNT_NAME))
    if acct is None:
        acct = PaperAccount(name=ACCOUNT_NAME, starting_capital=starting_capital, cash=starting_capital,
                            unsettled_cash=0.0, equity_peak=starting_capital, created_at=get_clock().now())
        db.add(acct)
        db.flush()
    return acct


def positions(db: Session, account_id: int) -> list[PaperPosition]:
    return list(db.scalars(select(PaperPosition).where(PaperPosition.account_id == account_id)))


def equity(db: Session, acct: PaperAccount) -> tuple[float, float]:
    """(equity, positions market value)."""
    pv = sum(p.qty * (p.last_price or p.avg_price) for p in positions(db, acct.id))
    return acct.cash + acct.unsettled_cash + pv, pv


def settle(acct: PaperAccount) -> None:
    acct.cash += acct.unsettled_cash
    acct.unsettled_cash = 0.0


class PaperBroker:
    name = "PAPER"

    def __init__(self, schedule: ChargeSchedule) -> None:
        self.schedule = schedule

    # ---- BrokerInterface
    def submit(self, db: Session, intent: OrderIntent) -> None:
        if intent.qty <= 0:
            transition(db, intent, "REJECTED", reason="quantity must be positive")
            return
        if intent.side == "SELL":
            pos = db.get(PaperPosition, (intent.account_id, intent.instrument_token))
            if pos is None or pos.qty < intent.qty:
                transition(db, intent, "REJECTED", reason="insufficient position to sell (no shorting in delivery)")
                return
        transition(db, intent, "OPEN", broker=self.name)

    def cancel(self, db: Session, intent: OrderIntent, reason: str) -> None:
        if intent.state in ("OPEN", "PARTIAL"):
            transition(db, intent, "CANCELLED", reason=reason)

    # ---- simulation
    def try_fill(self, db: Session, acct: PaperAccount, intent: OrderIntent, bar: Bar, slip: float) -> Fill | None:
        if intent.state not in ("OPEN", "PARTIAL"):
            return None
        price = fill_price(intent.side, intent.order_type, bar, slip, intent.limit_price, intent.trigger_price)
        if price is None:
            return None
        qty = capacity(intent.qty - intent.filled_qty, bar.volume)
        if qty <= 0:
            return None
        if intent.side == "BUY":
            cost = qty * price + float(leg_charges(self.schedule, "delivery", "buy", qty, price).total)
            if cost > acct.cash:
                qty = int(acct.cash // (price * 1.002))
                if qty <= 0:
                    transition(db, intent, "REJECTED", reason="insufficient settled cash at fill time")
                    return None
        return self.record_fill(db, acct, intent, qty, round(price, 4), bar)

    def record_fill(self, db: Session, acct: PaperAccount, intent: OrderIntent, qty: int, price: float,
                    bar: Bar) -> Fill:
        now = get_clock().now()
        day = to_ist(bar.ts).date()
        dp_applies = True
        if intent.side == "SELL":
            prior = db.scalar(select(func.count()).select_from(Fill).where(and_(
                Fill.account_id == acct.id, Fill.instrument_token == intent.instrument_token, Fill.side == "SELL",
                func.date(func.timezone("Asia/Kolkata", Fill.bar_ts)) == day)))
            dp_applies = not prior
        ch = leg_charges(self.schedule, "delivery", intent.side.lower(), qty, price, dp_applies=dp_applies)  # type: ignore[arg-type]
        charges = float(ch.total)
        fill = Fill(intent_id=intent.intent_id, account_id=acct.id, instrument_token=intent.instrument_token,
                    side=intent.side, qty=qty, price=price, charges=charges, charges_detail=ch.as_dict(), ts=now,
                    bar_ts=bar.ts, fill_model=FILL_MODEL)
        db.add(fill)
        prev_filled = intent.filled_qty
        intent.filled_qty += qty
        intent.avg_price = ((intent.avg_price or 0) * prev_filled + price * qty) / intent.filled_qty
        transition(db, intent, "FILLED" if intent.filled_qty >= intent.qty else "PARTIAL", qty=qty, price=price,
                   bar_ts=bar.ts.isoformat())
        if intent.side == "BUY":
            self._apply_buy(db, acct, intent, qty, price, charges, bar)
        else:
            self._apply_sell(db, acct, intent, qty, price, charges, bar)
        return fill

    def _apply_buy(self, db: Session, acct: PaperAccount, intent: OrderIntent, qty: int, price: float,
                   charges: float, bar: Bar) -> None:
        acct.cash -= qty * price + charges
        pos = db.get(PaperPosition, (acct.id, intent.instrument_token))
        if pos is None:
            pos = PaperPosition(account_id=acct.id, instrument_token=intent.instrument_token, symbol=intent.symbol,
                                qty=qty, avg_price=price, stop=intent.stop, initial_stop=intent.stop,
                                target=intent.target, strategy_id=intent.strategy_id, signal_id=intent.signal_id,
                                opened_at=bar.ts, bars_held=0, high_watermark=bar.high, low_watermark=bar.low,
                                entry_charges=charges, last_price=bar.close)
            db.add(pos)
        else:
            pos.avg_price = (pos.avg_price * pos.qty + price * qty) / (pos.qty + qty)
            pos.qty += qty
            pos.entry_charges += charges
            pos.last_price = bar.close

    def _apply_sell(self, db: Session, acct: PaperAccount, intent: OrderIntent, qty: int, price: float,
                    charges: float, bar: Bar) -> None:
        acct.unsettled_cash += qty * price
        acct.cash -= charges
        pos = db.get(PaperPosition, (acct.id, intent.instrument_token))
        if pos is None:  # defensive: should be impossible (submit() checks)
            return
        share = qty / pos.qty
        entry_ch = pos.entry_charges * share
        gross = (price - pos.avg_price) * qty
        net = gross - entry_ch - charges
        risk_ps = pos.avg_price - pos.initial_stop if pos.initial_stop else None
        db.add(JournalEntry(
            account_id=acct.id, instrument_token=pos.instrument_token, symbol=pos.symbol, strategy_id=pos.strategy_id,
            signal_id=pos.signal_id, opened_at=pos.opened_at, closed_at=bar.ts, qty=qty, entry_price=pos.avg_price,
            exit_price=price, initial_stop=pos.initial_stop, exit_reason=intent.reason or intent.action,
            gross_pnl=round(gross, 2), charges=round(entry_ch + charges, 2), net_pnl=round(net, 2),
            r_multiple=round(net / (risk_ps * qty), 4) if risk_ps and risk_ps > 0 else None,
            mae_r=round((pos.low_watermark - pos.avg_price) / risk_ps, 4) if risk_ps and risk_ps > 0 else None,
            mfe_r=round((pos.high_watermark - pos.avg_price) / risk_ps, 4) if risk_ps and risk_ps > 0 else None,
            bars_held=pos.bars_held, context={"fill_model": FILL_MODEL, "intent": str(intent.intent_id)},
        ))
        pos.entry_charges -= entry_ch
        pos.qty -= qty
        if pos.qty <= 0:
            db.delete(pos)


def protective_trigger(pos: PaperPosition, bar: Bar) -> tuple[str, str, float] | None:
    """(reason, order_type, price) if the position's broker-side stop or target triggers on ``bar``. Stop first."""
    if pos.stop is not None and (bar.open <= pos.stop or bar.low <= pos.stop) and not bar.locked_down:
        return "stop", "SL", pos.stop
    if pos.target is not None and (bar.open >= pos.target or bar.high >= pos.target):
        return "target", "LIMIT", pos.target
    return None


def bar_date(bar: Bar) -> date:
    return to_ist(bar.ts).date()


def ist_midnight(d: date) -> datetime:
    return datetime.combine(d, datetime.min.time(), IST)


__all__ = ["ACCOUNT_NAME", "PaperBroker", "equity", "get_account", "positions", "protective_trigger", "settle"]
