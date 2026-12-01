"""Phase 15 end to end on a real database with a fake Kite client (no real orders anywhere):
approval → fresh live Risk decision → LIMIT order → fill → position → GTT OCO → trailing → GTT-triggered stop exit →
journal; uncertain placement resolved by tag; kill switch; exit approval with re-pricing; reconciliation; loss guard."""

from __future__ import annotations

import itertools
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import fakeredis
import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.brokers.kite.gateway import KiteGateway
from app.brokers.kite.orders import KiteOrders
from app.brokers.zerodha import ZerodhaBroker
from app.core.calendar import CalendarFile, SessionTimes, TradingCalendar
from app.core.clock import IST, SimulatedClock, get_clock, set_clock
from app.core.config import get_settings
from app.core.mode import Mode, current_mode
from app.db.models import (
    Alert,
    Approval,
    Instrument,
    LiveEquitySnapshot,
    LiveFill,
    LivePosition,
    LiveTrade,
    OrderIntent,
    ReconciliationRun,
    StrategyState,
    SystemModeChange,
    TechnicalSnapshot,
)
from app.execution import killswitch
from app.live import approvals, guard, reconcile
from app.live import jobs as live_jobs
from app.live.desk import LiveDesk
from app.live.market import quote
from app.market_data import candles as cdl
from app.monitoring.desk import tick_floor
from app.risk import config as rcfg
from app.risk.charges import latest_schedule
from app.strategies.registry import get

pytestmark = pytest.mark.integration
D = date(2026, 12, 1)  # Tuesday
SID = "volume_breakout"


def at(h: int, m: int, d: date = D) -> datetime:
    return datetime.combine(d, time(h, m), IST).astimezone(UTC)


class FakeKite:
    """Stateful stand-in for kiteconnect.KiteConnect: an order book, trades, GTTs, quotes, holdings."""

    def __init__(self) -> None:
        self.book: list[dict[str, Any]] = []
        self.trades: dict[str, list[dict[str, Any]]] = {}
        self.gtt_store: dict[int, dict[str, Any]] = {}
        self.px: dict[str, float] = {}
        self.net: list[dict[str, Any]] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail_next: Exception | None = None
        self._ids = itertools.count(1)

    def set_access_token(self, _: str) -> None:
        pass

    def _maybe_fail(self) -> None:
        if self.fail_next is not None:
            exc, self.fail_next = self.fail_next, None
            raise exc

    def place_order(self, **kw: Any) -> str:
        self.calls.append(("place_order", kw))
        self._maybe_fail()
        oid = f"O{next(self._ids)}"
        self.book.append({"order_id": oid, "tag": kw["tag"], "status": "OPEN", "tradingsymbol": kw["tradingsymbol"],
                          "quantity": kw["quantity"], "filled_quantity": 0})
        return oid

    def cancel_order(self, variety: str, order_id: str, parent_order_id: Any = None) -> str:
        self.calls.append(("cancel_order", {"order_id": order_id}))
        next(o for o in self.book if o["order_id"] == order_id)["status"] = "CANCELLED"
        return order_id

    def fill(self, oid: str, qty: int, price: float) -> None:
        o = next(o for o in self.book if o["order_id"] == oid)
        o["status"], o["filled_quantity"] = "COMPLETE", qty
        ts = get_clock().now().astimezone(IST).replace(tzinfo=None)  # Kite sends naive IST
        self.trades.setdefault(oid, []).append({"trade_id": f"T{next(self._ids)}", "order_id": oid, "quantity": qty,
                                                "average_price": price, "fill_timestamp": ts})

    def orders(self) -> list[dict[str, Any]]:
        return [dict(o) for o in self.book]

    def order_trades(self, oid: str) -> list[dict[str, Any]]:
        return list(self.trades.get(oid, []))

    def place_gtt(self, **kw: Any) -> dict[str, Any]:
        self.calls.append(("place_gtt", kw))
        gid = next(self._ids)
        self.gtt_store[gid] = {"id": gid, "status": "active", "type": kw["trigger_type"],
                               "condition": {"trigger_values": kw["trigger_values"]},
                               "orders": [dict(o, result=None) for o in kw["orders"]]}
        return {"trigger_id": gid}

    def modify_gtt(self, **kw: Any) -> dict[str, Any]:
        self.calls.append(("modify_gtt", kw))
        g = self.gtt_store[kw["trigger_id"]]
        g["type"], g["condition"]["trigger_values"] = kw["trigger_type"], kw["trigger_values"]
        g["orders"] = [dict(o, result=None) for o in kw["orders"]]
        return {"trigger_id": kw["trigger_id"]}

    def delete_gtt(self, trigger_id: int) -> dict[str, Any]:
        self.calls.append(("delete_gtt", {"trigger_id": trigger_id}))
        self.gtt_store[trigger_id]["status"] = "deleted"
        return {"trigger_id": trigger_id}

    def get_gtt(self, trigger_id: int) -> dict[str, Any]:
        return self.gtt_store[trigger_id]

    def get_gtts(self) -> list[dict[str, Any]]:
        return list(self.gtt_store.values())

    def quote(self, keys: list[str]) -> dict[str, Any]:
        out = {}
        for k in keys:
            p = self.px[k.split(":")[1]]
            out[k] = {"last_price": p, "depth": {"buy": [{"price": p - 0.05}], "sell": [{"price": p + 0.05}]},
                      "lower_circuit_limit": round(p * 0.9, 2), "upper_circuit_limit": round(p * 1.1, 2)}
        return out

    def ltp(self, keys: list[str]) -> dict[str, Any]:
        return {k: {"last_price": self.px[k.split(":")[1]]} for k in keys if k.split(":")[1] in self.px}

    def margins(self) -> dict[str, Any]:
        return {"equity": {"available": {"live_balance": 1_000_000.0}}}

    def holdings(self) -> list[dict[str, Any]]:
        return []

    def positions(self) -> dict[str, Any]:
        return {"net": self.net}


def calendar() -> TradingCalendar:
    return TradingCalendar([CalendarFile(exchange="NSE", year=2026, source_url="https://example.org/cal",  # type: ignore[arg-type]
                                         verified_on=date(2026, 1, 1),
                                         regular_session=SessionTimes(open=time(9, 15), close=time(15, 30)))])


@pytest.fixture(scope="module")
def seeded(engine: Engine) -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with sessionmaker(bind=engine)() as db:
        for tok, sym in ((6601, "LIVA"), (6602, "LIVB")):
            db.merge(Instrument(instrument_token=tok, exchange_token=tok, tradingsymbol=sym, name=sym, exchange="NSE",
                                segment="NSE", instrument_type="EQ", lot_size=1, tick_size=0.05, first_seen_at=now,
                                last_seen_at=now))
        days = [D - timedelta(days=k) for k in range(40, 0, -1) if (D - timedelta(days=k)).weekday() < 5]
        cdl.upsert(db, 6601, "day", [cdl.Candle(datetime.combine(d, time(), IST).astimezone(UTC), 500, 505, 495, 500,
                                                5_000_000) for d in days], source="kite_hist")
        db.add(TechnicalSnapshot(instrument_token=6601, date=days[-1], values={"atr14": 10.0}, flags={}, setups={},
                                 engine_version="t", indicator_version="t", published_at=now, computed_at=now))
        db.add(StrategyState(strategy_id=SID, version=get(SID).spec.version, state="LIVE_ELIGIBLE", changed_at=now,
                             changed_by="test"))
        db.commit()


def test_assisted_live_flow(seeded: None, engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    set_clock(SimulatedClock(at(10, 0)))
    db = sessionmaker(bind=engine)()
    try:
        _flow(db, monkeypatch)
    finally:
        db.rollback()
        db.close()


def _flow(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    cal = calendar()
    clock = get_clock()
    assert isinstance(clock, SimulatedClock)
    fk = FakeKite()
    gw = KiteGateway("k", "t", client=fk, sleep=lambda _: None)
    broker = ZerodhaBroker(KiteOrders(gw), latest_schedule(get_settings().charges_dir))
    desk = LiveDesk(db, fakeredis.FakeRedis(), broker, gw)
    monkeypatch.setattr(live_jobs, "broker_for", lambda _db: (broker, gw))

    _, cfg = rcfg.active(db)
    rcfg.save_new_version(db, cfg.model_copy(update={"live_capital_cap_inr": 50_000.0}), "tester", "cap", "PAPER")
    db.add(SystemModeChange(mode="ASSISTED", changed_at=clock.now(), changed_by="test", reason="test"))
    fk.px = {"LIVA": 502.0, "LIVB": 200.0}
    assert reconcile.run(db, broker, gw).ok  # nothing live yet → clean
    db.flush()

    # ---- entry: card → your approval → fresh live risk decision → one LIMIT CNC order
    card = approvals.queue_entry(db, cal, signal_id=None, token=6601, symbol="LIVA", strategy_id=SID, limit=505.0,
                                 stop=470.0, target=570.0, zone=(470.0, 505.0), card={}, qty_preview=3)
    assert card is not None and card.expires_at == at(10, 5)
    assert approvals.queue_entry(db, cal, signal_id=None, token=6601, symbol="LIVA", strategy_id=SID, limit=505.0,
                                 stop=470.0, target=570.0, zone=(470.0, 505.0), card={}, qty_preview=3) is None
    a = approvals.approve(db, card.id, "tester", desk, cal, quote(gw, "LIVA"))
    assert a.status == "approved", a.note
    it = db.get(OrderIntent, a.intent_id)
    assert it is not None and it.state == "OPEN" and it.broker == "ZERODHA" and it.broker_order_id == "O1"
    placed = fk.calls[-1][1]
    assert placed["order_type"] == "LIMIT" and placed["price"] == 505.0 and placed["product"] == "CNC"
    qty = it.qty
    assert 0 < qty <= 4  # 0.25% of the ₹50,000 cap = ₹125 risk at ~₹36/share

    # ---- fill → position → GTT OCO (stop leg is a LIMIT 2% under the stop)
    fk.fill("O1", qty, 504.0)
    fk.px["LIVA"] = 504.0
    out = desk.run_cycle()
    assert out["fills"] == 1 and it.state == "FILLED"
    pos = db.get(LivePosition, 6601)
    assert pos is not None and pos.qty == qty and pos.avg_price == 504.0 and pos.gtt_trigger_id is not None
    g = fk.gtt_store[pos.gtt_trigger_id]
    assert g["type"] == "two-leg" and g["condition"]["trigger_values"] == [470.0, 570.0]
    assert [o["price"] for o in g["orders"]] == [tick_floor(470 * 0.98), 570.0]

    # ---- reconciliation: clean when Zerodha shows the CNC position; an issue when it doesn't
    fk.net = [{"tradingsymbol": "LIVA", "product": "CNC", "quantity": qty}]
    assert reconcile.run(db, broker, gw).ok
    fk.net = []
    bad = reconcile.run(db, broker, gw)
    assert not bad.ok and "Zerodha quantity 0" in bad.issues[0]
    assert not reconcile.is_clean(db, 15)
    fk.net = [{"tradingsymbol": "LIVA", "product": "CNC", "quantity": qty}]
    assert reconcile.run(db, broker, gw).ok

    # ---- trailing a stop re-prices the GTT (never widened: that's the Risk Engine's job, L06c)
    pos.stop = 480.0
    desk.run_cycle()
    assert fk.gtt_store[pos.gtt_trigger_id]["condition"]["trigger_values"] == [480.0, 570.0]

    # ---- the GTT stop triggers at Zerodha: its (untagged) order fills → position closed, journal "stop"
    g = fk.gtt_store[pos.gtt_trigger_id]
    g["status"] = "triggered"
    g["orders"][0]["result"] = {"order_result": {"order_id": "G1", "status": "success"}}
    fk.book.append({"order_id": "G1", "tag": None, "status": "OPEN", "tradingsymbol": "LIVA", "quantity": qty,
                    "filled_quantity": 0})
    fk.fill("G1", qty, 478.0)
    clock.advance(timedelta(minutes=1))
    desk.run_cycle()
    assert db.get(LivePosition, 6601) is None
    t = db.scalars(select(LiveTrade)).one()
    assert t.exit_reason == "stop" and t.exit_price == 478.0 and t.net_pnl < 0 and t.r_multiple is not None
    assert db.scalars(select(LiveFill).where(LiveFill.source == "gtt")).one().qty == qty
    fk.net = []

    # ---- an uncertain placement is never resubmitted: UNKNOWN, then resolved from the order book
    fk.px["LIVA"] = 500.0
    reconcile.run(db, broker, gw)
    card2 = approvals.queue_entry(db, cal, signal_id=None, token=6601, symbol="LIVA", strategy_id=SID, limit=505.0,
                                  stop=470.0, target=570.0, zone=(470.0, 505.0), card={}, qty_preview=3)
    assert card2 is not None
    from kiteconnect import exceptions as kex

    fk.fail_next = kex.NetworkException("read timeout")
    a2 = approvals.approve(db, card2.id, "tester", desk, cal, quote(gw, "LIVA"))
    it2 = db.get(OrderIntent, a2.intent_id)
    assert it2 is not None and it2.state == "UNKNOWN"
    placements = sum(1 for c in fk.calls if c[0] == "place_order")
    clock.advance(timedelta(minutes=3))
    desk.run_cycle()
    assert it2.state == "REJECTED" and sum(1 for c in fk.calls if c[0] == "place_order") == placements

    # ---- the kill switch cancels open live entries at Zerodha and expires pending entry cards
    reconcile.run(db, broker, gw)
    card3 = approvals.queue_entry(db, cal, signal_id=None, token=6601, symbol="LIVA", strategy_id=SID, limit=505.0,
                                  stop=470.0, target=570.0, zone=(470.0, 505.0), card={}, qty_preview=3)
    assert card3 is not None
    a3 = approvals.approve(db, card3.id, "tester", desk, cal, quote(gw, "LIVA"))
    it3 = db.get(OrderIntent, a3.intent_id)
    assert it3 is not None and it3.state == "OPEN"
    pending = approvals.queue_entry(db, cal, signal_id=None, token=6601, symbol="LIVA", strategy_id=SID, limit=505.0,
                                    stop=470.0, target=570.0, zone=(470.0, 505.0), card={}, qty_preview=3)
    assert pending is not None
    killswitch.engage(db, "test", "tester", "drill")
    assert ("cancel_order", {"order_id": it3.broker_order_id}) in fk.calls and pending.status == "expired"
    desk.run_cycle()
    assert it3.state == "CANCELLED"
    killswitch.rearm(db, "tester", "drill over")

    # ---- exit approval: GTT deleted first, then a marketable LIMIT sell; unfilled → cancelled and re-priced
    gid = broker.orders.place_gtt(symbol="LIVB", qty=5, last_price=200.0, stop_trigger=190.0, stop_limit=186.2,
                                  target_trigger=230.0, target_limit=230.0)
    posb = LivePosition(instrument_token=6602, symbol="LIVB", qty=5, avg_price=200.0, stop=190.0, initial_stop=190.0,
                        target=230.0, strategy_id=SID, opened_at=clock.now(), entry_charges=1.0, bars_held=10,
                        gtt_trigger_id=gid, gtt_qty=5, gtt_stop=190.0, gtt_target=230.0, last_price=200.0,
                        updated_at=clock.now())
    db.add(posb)
    db.flush()
    xcard = approvals.queue_exit(db, cal, posb, "time_stop")
    assert xcard is not None and xcard.expires_at == at(15, 30)
    xa = approvals.approve(db, xcard.id, "tester", desk, cal, quote(gw, "LIVB"))
    assert xa.status == "approved" and ("delete_gtt", {"trigger_id": gid}) in fk.calls
    sell = db.get(OrderIntent, xa.intent_id)
    assert sell is not None and sell.side == "SELL" and sell.limit_price == tick_floor(200 * 0.98)
    fk.px["LIVB"] = 190.0  # market falls through the limit
    clock.advance(timedelta(minutes=2))
    desk.run_cycle()  # → cancel requested
    assert ("cancel_order", {"order_id": sell.broker_order_id}) in fk.calls
    desk.run_cycle()  # sync sees CANCELLED → re-priced from the last price
    assert sell.state == "CANCELLED"
    resell = db.scalars(select(OrderIntent).where(OrderIntent.symbol == "LIVB", OrderIntent.state == "OPEN")).one()
    assert resell.limit_price == tick_floor(190 * 0.98) and resell.order_type == "LIMIT"

    # ---- the live loss guard: a breached live loss limit switches back to PAPER
    db.add(LiveEquitySnapshot(date=D - timedelta(days=1), equity=50_700.0, realized=0.0, unrealized=0.0,
                              cap=50_000.0, taken_at=clock.now()))
    db.flush()
    _, cfg = rcfg.active(db)
    found = guard.enforce(db, desk.portfolio(), cfg, broker)
    assert found and found[0].startswith("daily") and current_mode(db) is Mode.PAPER
    assert db.scalars(select(Alert).where(Alert.text.like("%Switched to PAPER%"))).first() is not None
    assert db.scalars(select(Approval).where(Approval.status == "pending", Approval.kind == "entry")).first() is None
    assert db.scalars(select(ReconciliationRun)).first() is not None


def test_live_gates_and_paper_evidence(seeded: None, engine: Engine) -> None:
    from app.backtesting.service import gate_check
    from app.core.mode import ModeChangeRefused, change_mode
    from app.db.models import LiveAcknowledgement
    from app.live import gates

    set_clock(SimulatedClock(at(10, 0)))
    db = sessionmaker(bind=engine)()
    try:
        unmet = gates.unmet(db, "ASSISTED")
        text = " | ".join(unmet)
        for needle in ("capital cap", "static IP", "compliance", "reconciliation"):
            assert needle in text, needle
        auto_missing = " | ".join(gates.unmet(db, "AUTO"))  # Phase 16: ASSISTED gates + the AUTO track record
        assert "capital cap" in auto_missing and "ASSISTED mode (has" in auto_missing and gates.unmet(db, "PAPER") == []
        with pytest.raises(ModeChangeRefused):
            change_mode(db, Mode.ASSISTED, "tester", "try")
        version = get(SID).spec.version
        missing, ev = gate_check(db, SID, version, "PAPER_VALIDATED")
        assert ev["paper"]["trades"] == 0 and any("paper trading days" in m for m in missing)
        assert any("closed paper trades" in m for m in missing)
        missing, _ = gate_check(db, SID, version, "LIVE_ELIGIBLE")
        assert any("PAPER_VALIDATED first" in m for m in missing) and any("compliance" in m for m in missing)
        db.add(LiveAcknowledgement(ts=get_clock().now(), kind="compliance_review", value="reviewed", actor="tester"))
        db.add(LiveAcknowledgement(ts=get_clock().now(), kind="static_ip", value="203.0.113.7", actor="tester"))
        db.flush()
        missing, _ = gate_check(db, SID, version, "LIVE_ELIGIBLE")
        assert not any("compliance" in m for m in missing)
        assert "static IP" not in " | ".join(gates.unmet(db, "ASSISTED"))
        missing, _ = gate_check(db, SID, version, "LIVE")
        assert any("ASSISTED first" in m for m in missing)
    finally:
        db.rollback()
        db.close()
