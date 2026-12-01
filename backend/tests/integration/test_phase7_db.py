"""Phase 7 integration: risk → signed decision → execution → paper broker → fills → journal, with the kill switch,
partial fills, end-of-day expiry, T+1 settlement, ledger integrity and Telegram command filtering."""

from __future__ import annotations

import copy
from datetime import UTC, date, datetime, timedelta
from typing import Any

import fakeredis
import pytest
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.brokers.fills import Bar
from app.brokers.paper import equity, positions
from app.core.clock import IST, SimulatedClock, set_clock
from app.db.models import Alert, EquitySnapshot, Instrument, JournalEntry, OrderIntent, PaperPosition
from app.execution import killswitch
from app.execution.engine import ExecutionRefused, submit
from app.market_data import candles as cdl
from app.monitoring.desk import Desk, tick_floor
from app.notifications import alerts
from app.portfolio import paper_state
from app.risk import service as risk_service
from app.risk.engine import OrderRequest

pytestmark = pytest.mark.integration
D = date(2026, 12, 1)  # a Tuesday


def at(h: int, m: int, d: date = D) -> datetime:
    return datetime.combine(d, datetime.min.time(), IST).replace(hour=h, minute=m).astimezone(UTC)


@pytest.fixture(scope="module")
def seeded(engine: Engine) -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with sessionmaker(bind=engine)() as db:
        for tok, sym in ((5501, "PAPA"), (5502, "PAPB")):
            db.merge(Instrument(instrument_token=tok, exchange_token=tok, tradingsymbol=sym, name=sym, exchange="NSE",
                                segment="NSE", instrument_type="EQ", lot_size=1, tick_size=0.05, first_seen_at=now,
                                last_seen_at=now))
            days = [D - timedelta(days=k) for k in range(40, 0, -1) if (D - timedelta(days=k)).weekday() < 5]
            cdl.upsert(db, tok, "day", [cdl.Candle(datetime.combine(d, datetime.min.time(), IST).astimezone(UTC),
                                                   500, 505, 495, 500, 5_000_000) for d in days], source="kite_hist")
        db.commit()


def entry_record(db: Session, desk: Desk, tok: int, sym: str, **kw: Any) -> dict[str, Any]:
    req = OrderRequest(instrument_token=tok, symbol=sym, action="BUY_TO_OPEN_LONG", mode="PAPER", entry=505.0,
                       stop=470.0, target=570.0, strategy_id="volume_breakout", strategy_state="OOS_VALIDATED",
                       atr=10.0, median_volume_20=5_000_000, median_traded_value_20=2.5e9, lot_size=1,
                       tick_size=0.05, est_cost_per_share=1.2, **kw)
    return risk_service.decide(db, req, paper_state.build(db, desk.acct, desk.limiter), "paper")


def test_full_paper_loop(seeded: None, engine: Engine) -> None:
    set_clock(SimulatedClock(at(8, 30)))
    db = sessionmaker(bind=engine)()
    try:
        _loop(db)
    finally:
        db.rollback()
        db.close()


def _loop(db: Session) -> None:
    desk = Desk(db, fakeredis.FakeRedis())
    start_cash = desk.acct.cash

    rec = entry_record(db, desk, 5501, "PAPA")
    assert rec["approved"], rec["reasons"]
    qty = rec["approved_qty"]
    it = submit(db, desk.broker, desk.limiter, desk.key, rec, desk.acct.id, D, "LIMIT", 505.0)
    assert it.state == "OPEN" and len(it.tag) == 20
    assert submit(db, desk.broker, desk.limiter, desk.key, rec, desk.acct.id, D, "LIMIT", 505.0) is it  # idempotent
    forged = copy.deepcopy(rec)
    forged["decision_id"], forged["approved_qty"] = "00000000-0000-0000-0000-000000000001", 10_000
    with pytest.raises(ExecutionRefused, match="did not verify"):
        submit(db, desk.broker, desk.limiter, desk.key, forged, desk.acct.id, D, "LIMIT", 505.0)

    set_clock(SimulatedClock(at(9, 17)))
    ev = desk.process_bar(5501, Bar(at(9, 15), 502, 506, 500, 504, 1_000_000))
    db.commit()
    assert ev and it.state == "FILLED" and it.avg_price == pytest.approx(502 * 1.0005)
    pos = positions(db, desk.acct.id)[0]
    assert pos.qty == qty and pos.stop == 470.0 and pos.target == 570.0

    # Kill switch blocks new entries twice over (Risk Engine K01 and Execution's own check), never protective exits.
    approved_before = entry_record(db, desk, 5502, "PAPB")
    assert approved_before["approved"]
    killswitch.engage(db, "test", "t", "drill")
    db.commit()
    with pytest.raises(ExecutionRefused, match="kill switch"):  # Execution's independent check
        submit(db, desk.broker, desk.limiter, desk.key, approved_before, desk.acct.id, D, "LIMIT", 505.0)
    k01 = entry_record(db, desk, 5502, "PAPB")  # Risk Engine now rejects too
    assert not k01["approved"] and any(x.startswith("K01") for x in k01["reasons"])
    set_clock(SimulatedClock(at(11, 1)))
    ev = desk.process_bar(5501, Bar(at(11, 0), 480, 481, 465, 468, 1_000_000))
    db.commit()
    assert any("exit stop" in e for e in ev)
    assert positions(db, desk.acct.id) == []
    j = db.scalars(select(JournalEntry)).one()
    assert j.exit_reason == "stop" and j.exit_price == pytest.approx(470 * 0.9995) and j.r_multiple < -1

    # Ledger integrity: with no positions, cash + unsettled = start + realised net P&L.
    eq, pv = equity(db, desk.acct)
    assert pv == 0 and eq == pytest.approx(start_cash + j.net_pnl, abs=0.02)
    assert desk.acct.unsettled_cash > 0

    # Partial fills on thin volume, then end-of-day expiry of the remainder.
    killswitch.rearm(db, "t", "drill over")
    db.commit()
    rec2 = entry_record(db, desk, 5502, "PAPB")
    it2 = submit(db, desk.broker, desk.limiter, desk.key, rec2, desk.acct.id, D, "LIMIT", 505.0)
    set_clock(SimulatedClock(at(12, 1)))
    desk.process_bar(5502, Bar(at(12, 0), 501, 503, 500, 502, 40))  # 25% of 40 = 10 shares
    db.commit()
    assert it2.state == "PARTIAL" and it2.filled_qty == 10
    set_clock(SimulatedClock(at(16, 50)))
    summary = desk.end_of_day(D)
    db.refresh(it2)
    assert it2.state == "EXPIRED" and summary["expired"] >= 1
    assert db.get(EquitySnapshot, (desk.acct.id, D)) is not None

    # T+1: yesterday's sale proceeds become spendable at the next session.
    unsettled = desk.acct.unsettled_cash
    cash_before = desk.acct.cash
    desk.acct.last_processed_at = at(15, 30)
    desk.start_session(D + timedelta(days=1))
    assert desk.acct.unsettled_cash == 0 and desk.acct.cash == pytest.approx(cash_before + unsettled)

    # Order history is append-only.
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("DELETE FROM order_events"))
    db.rollback()
    states = [r[0] for r in db.execute(text(
        "SELECT to_state FROM order_events WHERE intent_id = :i ORDER BY id"), {"i": it.intent_id})]
    assert states == ["OPEN", "FILLED"]


def test_gap_through_stop_reprices_then_alerts(seeded: None, engine: Engine) -> None:
    """No market orders: the stop is an SL (stop-limit); a gap through its limit leaves it unfilled, so it is
    re-priced from the close (budget 1 here), then a high alert; it fills once the market trades back to the limit."""
    d2 = D + timedelta(days=1)
    set_clock(SimulatedClock(at(9, 0, d2)))
    db = sessionmaker(bind=engine)()
    try:
        now = datetime(2026, 1, 1, tzinfo=UTC)
        db.merge(Instrument(instrument_token=5503, exchange_token=5503, tradingsymbol="PAPC", name="PAPC",
                            exchange="NSE", segment="NSE", instrument_type="EQ", lot_size=1, tick_size=0.05,
                            first_seen_at=now, last_seen_at=now))
        db.flush()
        desk = Desk(db, fakeredis.FakeRedis())
        desk.max_reprices = 1
        rec = entry_record(db, desk, 5503, "PAPC")
        assert rec["approved"], rec["reasons"]
        submit(db, desk.broker, desk.limiter, desk.key, rec, desk.acct.id, d2, "LIMIT", 505.0)

        def step(m: int, o: float, h: float, lo: float, c: float) -> list[str]:
            set_clock(SimulatedClock(at(9, m + 1, d2)))
            ev = desk.process_bar(5503, Bar(at(9, m, d2), o, h, lo, c, 1_000_000))
            db.flush()
            return ev

        def open_exit() -> OrderIntent | None:
            return db.scalar(select(OrderIntent).where(OrderIntent.instrument_token == 5503, OrderIntent.side == "SELL",
                                                       OrderIntent.state.in_(("OPEN", "PARTIAL"))))

        step(15, 502, 506, 500, 504)
        assert db.get(PaperPosition, (desk.acct.id, 5503)) is not None
        step(20, 440, 445, 438, 442)  # gaps through stop 470 and its limit 460.60
        sl = open_exit()
        assert sl is not None and sl.order_type == "SL" and sl.trigger_price == 470.0 and sl.limit_price == 460.6
        ev = step(21, 441, 443, 436, 437)  # still below the limit → cancel + re-price off the close
        assert any(e.startswith("reprice stop") for e in ev) and sl.state == "CANCELLED"
        new = open_exit()
        assert new is not None and new.order_type == "LIMIT" and new.limit_price == tick_floor(437 * 0.98) == 428.25
        assert step(22, 420, 425, 418, 421) == []  # budget used: alert, no new order
        assert open_exit() is new
        stuck = db.scalars(select(Alert).where(Alert.dedup_key == f"exitstuck:PAPC:{d2}")).one()
        assert stuck.priority == "high" and "Act manually" in stuck.text
        ev = step(23, 427, 430, 426, 429)  # trades back up to the limit
        assert any("@ 428.25" in e for e in ev) and db.get(PaperPosition, (desk.acct.id, 5503)) is None
    finally:
        db.rollback()
        db.close()


class FakeTelegram:
    def __init__(self, updates: list[dict[str, Any]]) -> None:
        self._updates = updates
        self.sent: list[tuple[str, str]] = []

    def updates(self, offset: int | None) -> list[dict[str, Any]]:
        return self._updates

    def send(self, chat_id: str, text: str) -> None:
        self.sent.append((chat_id, text))


def test_telegram_commands_only_from_my_chat(seeded: None, db: Session) -> None:
    if killswitch.is_engaged(db):
        killswitch.rearm(db, "t", "test setup")
        db.commit()
    r = fakeredis.FakeRedis()
    fake = FakeTelegram([
        {"update_id": 1, "message": {"chat": {"id": 999}, "text": "/kill"}},  # stranger → ignored
        {"update_id": 2, "message": {"chat": {"id": 42}, "text": "/status"}},
    ])
    handled = alerts.poll_commands(db, fake, "42", r)  # type: ignore[arg-type]
    assert handled == ["/status"] and fake.sent and fake.sent[0][0] == "42" and "Mode: PAPER" in fake.sent[0][1]
    assert int(r.get("nexus:telegram:offset") or 0) == 2
    before = killswitch.is_engaged(db)
    fake2 = FakeTelegram([{"update_id": 3, "message": {"chat": {"id": 42}, "text": "/kill"}}])
    alerts.poll_commands(db, fake2, "42", r)  # type: ignore[arg-type]
    assert killswitch.is_engaged(db) and not before


def test_alerts_dedup_and_not_configured(db: Session) -> None:
    a = alerts.enqueue(db, "x", "hello", dedup_key="same")
    b = alerts.enqueue(db, "x", "hello again", dedup_key="same")
    assert a is not None and b is None and a.text.startswith("Mode: PAPER")
    alerts.send_pending(db, None, "")
    assert a.status == "not_configured"
    assert db.scalar(select(func.count()).select_from(OrderIntent)) >= 0
