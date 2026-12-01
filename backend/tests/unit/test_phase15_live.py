"""Phase 15 pure parts: Kite order wrapper (no retries, no market orders, GTT shape), order-status mapping, live quote
parsing, approval windows, live loss guard, ZerodhaBroker.submit outcomes."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest
from kiteconnect import exceptions as kex

from app.brokers.kite.gateway import KiteGateway
from app.brokers.kite.orders import KiteOrderRejected, KiteOrders, KiteOrderUncertain
from app.brokers.zerodha import ZerodhaBroker, kite_state
from app.core.calendar import CalendarFile, SessionTimes, TradingCalendar
from app.core.clock import IST
from app.db.models import OrderIntent
from app.live.approvals import window
from app.live.guard import breaches
from app.live.market import parse_quote
from app.risk.config import DEFAULT
from app.risk.engine import PortfolioState


class FakeKite:
    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail = fail

    def set_access_token(self, _: str) -> None:
        pass

    def _rec(self, name: str, **kw: Any) -> Any:
        self.calls.append((name, kw))
        if self.fail is not None:
            raise self.fail
        return {"place_order": "OID1", "place_gtt": {"trigger_id": 42}}.get(name, {})

    def place_order(self, **kw: Any) -> Any:
        return self._rec("place_order", **kw)

    def cancel_order(self, **kw: Any) -> Any:
        return self._rec("cancel_order", **kw)

    def place_gtt(self, **kw: Any) -> Any:
        return self._rec("place_gtt", **kw)

    def modify_gtt(self, **kw: Any) -> Any:
        return self._rec("modify_gtt", **kw)

    def delete_gtt(self, trigger_id: int) -> Any:
        return self._rec("delete_gtt", trigger_id=trigger_id)


def orders(fail: Exception | None = None) -> tuple[KiteOrders, FakeKite]:
    fk = FakeKite(fail)
    gw = KiteGateway("k", "t", client=fk, sleep=lambda _: None)
    return KiteOrders(gw), fk


def test_place_sends_a_cnc_day_limit_order_once() -> None:
    o, fk = orders()
    assert o.place(symbol="INFY", side="BUY", qty=3, order_type="LIMIT", price=1500.0, trigger_price=None,
                   tag="T" * 20) == "OID1"
    name, kw = fk.calls[0]
    assert name == "place_order" and kw["product"] == "CNC" and kw["validity"] == "DAY" and kw["variety"] == "regular"
    assert kw["order_type"] == "LIMIT" and kw["exchange"] == "NSE" and kw["tag"] == "T" * 20


@pytest.mark.parametrize("otype", ["MARKET", "SL-M"])
def test_market_and_slm_orders_are_refused_before_reaching_kite(otype: str) -> None:
    o, fk = orders()
    with pytest.raises(ValueError, match="not allowed"):
        o.place(symbol="INFY", side="SELL", qty=1, order_type=otype, price=1.0, trigger_price=1.0, tag="x")
    assert fk.calls == []
    with pytest.raises(ValueError, match="trigger"):
        o.place(symbol="INFY", side="SELL", qty=1, order_type="SL", price=1.0, trigger_price=None, tag="x")


@pytest.mark.parametrize(("exc", "kind"), [
    (kex.NetworkException("timeout"), KiteOrderUncertain),
    (kex.GeneralException("502"), KiteOrderUncertain),
    (kex.InputException("bad price"), KiteOrderRejected),
    (kex.OrderException("rms"), KiteOrderRejected),
])
def test_writes_are_never_retried(exc: Exception, kind: type[Exception]) -> None:
    o, fk = orders(exc)
    with pytest.raises(kind):
        o.place(symbol="INFY", side="BUY", qty=1, order_type="LIMIT", price=10.0, trigger_price=None, tag="x")
    assert len(fk.calls) == 1  # exactly one attempt, whatever happened


def test_gtt_shapes() -> None:
    o, fk = orders()
    assert o.place_gtt(symbol="INFY", qty=3, last_price=100.0, stop_trigger=95.0, stop_limit=93.1,
                       target_trigger=110.0, target_limit=110.0) == 42
    kw = fk.calls[-1][1]
    assert kw["trigger_type"] == "two-leg" and kw["trigger_values"] == [95.0, 110.0]
    assert [leg["price"] for leg in kw["orders"]] == [93.1, 110.0]
    assert all(leg["order_type"] == "LIMIT" and leg["transaction_type"] == "SELL" and leg["quantity"] == 3
               for leg in kw["orders"])
    o.place_gtt(symbol="INFY", qty=3, last_price=100.0, stop_trigger=95.0, stop_limit=93.1, target_trigger=None,
                target_limit=None)
    assert fk.calls[-1][1]["trigger_type"] == "single" and fk.calls[-1][1]["trigger_values"] == [95.0]
    with pytest.raises(ValueError):
        o.place_gtt(symbol="INFY", qty=3, last_price=100.0, stop_trigger=95.0, stop_limit=96.0, target_trigger=None,
                    target_limit=None)
    with pytest.raises(ValueError):
        o.place_gtt(symbol="INFY", qty=3, last_price=100.0, stop_trigger=95.0, stop_limit=93.0, target_trigger=90.0,
                    target_limit=90.0)


@pytest.mark.parametrize(("status", "filled", "qty", "state"), [
    ("COMPLETE", 10, 10, "FILLED"), ("OPEN", 0, 10, "OPEN"), ("OPEN", 4, 10, "PARTIAL"),
    ("TRIGGER PENDING", 0, 10, "OPEN"), ("VALIDATION PENDING", 0, 10, "OPEN"), ("REJECTED", 0, 10, "REJECTED"),
    ("CANCELLED", 3, 10, "CANCELLED"), ("OPEN", 10, 10, "FILLED"),
])
def test_kite_status_mapping(status: str, filled: int, qty: int, state: str) -> None:
    assert kite_state(status, filled, qty) == state


def test_parse_quote_spread_and_band() -> None:
    q = parse_quote({"last_price": 100.0, "depth": {"buy": [{"price": 99.9}], "sell": [{"price": 100.1}]},
                     "lower_circuit_limit": 80.0, "upper_circuit_limit": 120.0})
    assert q is not None and q.spread_pct == pytest.approx(0.2) and q.circuit_upper == 120.0
    assert parse_quote({"last_price": 0}) is None
    assert parse_quote({"last_price": 5.0, "depth": {}}).spread_pct is None  # type: ignore[union-attr]


def cal() -> TradingCalendar:
    return TradingCalendar([CalendarFile(exchange="NSE", year=2026, source_url="https://example.org/cal",  # type: ignore[arg-type]
                                         verified_on=date(2026, 1, 1),
                                         regular_session=SessionTimes(open=time(9, 15), close=time(15, 30)))])


def ist(d: int, h: int, m: int) -> datetime:
    return datetime(2026, 12, d, h, m, tzinfo=IST)


def test_approval_windows() -> None:
    c, ttl = cal(), timedelta(minutes=5)
    assert window(c, ist(1, 10, 0), ttl) == (ist(1, 10, 0), ist(1, 10, 5))  # market open: now + 5 min
    assert window(c, ist(1, 8, 0), ttl) == (ist(1, 9, 15), ist(1, 9, 20))  # before the open: today's open
    assert window(c, ist(1, 18, 0), ttl) == (ist(2, 9, 15), ist(2, 9, 20))  # after the close: next session
    assert window(c, ist(4, 18, 0), ttl) == (ist(7, 9, 15), ist(7, 9, 20))  # Friday evening → Monday
    assert window(c, ist(1, 15, 28), ttl)[1] == ist(1, 15, 30)  # never past the close
    assert window(c, ist(1, 18, 0), timedelta(0), whole_session=True) == (ist(2, 9, 15), ist(2, 15, 30))


def test_guard_breaches_use_the_live_limits_on_the_cap() -> None:
    cfg = DEFAULT.model_copy(update={"live_capital_cap_inr": 50_000.0})
    ok = PortfolioState(capital=50_000, available_cash=50_000, equity_peak=50_000, day_pnl=-499)
    assert breaches(ok, cfg) == []
    bad = PortfolioState(capital=47_000, available_cash=0, equity_peak=50_000, day_pnl=-500, week_pnl=-1000)
    found = breaches(bad, cfg)
    assert any(f.startswith("daily") for f in found) and any(f.startswith("weekly") for f in found)
    assert any(f.startswith("drawdown") for f in found)  # 6% > 5%


def intent(**kw: Any) -> OrderIntent:
    now = datetime(2026, 12, 1, 4, 0, tzinfo=UTC)
    base: dict[str, Any] = dict(intent_id=uuid.uuid4(), decision_id=uuid.uuid4(), tag="A" * 20, account_id=0,
                                broker="ZERODHA", instrument_token=1, symbol="INFY", action="BUY_TO_OPEN_LONG",
                                side="BUY", qty=3, order_type="LIMIT", limit_price=1500.0, trigger_price=None,
                                valid_for_date=now.date(), state="CREATED", filled_qty=0, created_at=now,
                                updated_at=now)
    base.update(kw)
    return OrderIntent(**base)


@pytest.mark.parametrize(("fail", "state"), [
    (None, "OPEN"), (kex.InputException("bad"), "REJECTED"), (kex.NetworkException("t/o"), "UNKNOWN"),
    (kex.TokenException("expired"), "REJECTED"),
])
def test_submit_outcomes(fail: Exception | None, state: str) -> None:
    o, _ = orders(fail)
    it = intent()
    ZerodhaBroker(o, MagicMock()).submit(MagicMock(), it)
    assert it.state == state
    assert (it.broker_order_id == "OID1") == (state == "OPEN")


def test_submit_refuses_non_limit_orders_without_calling_kite() -> None:
    o, fk = orders()
    it = intent(order_type="MARKET")
    ZerodhaBroker(o, MagicMock()).submit(MagicMock(), it)
    assert it.state == "REJECTED" and fk.calls == []
