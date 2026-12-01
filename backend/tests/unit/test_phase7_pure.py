import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import fakeredis
import httpx
import pytest

from app.brokers.fills import Bar, capacity, fill_price, slippage
from app.brokers.paper import protective_trigger
from app.execution.engine import RateLimiter, make_tag
from app.execution.states import TERMINAL, TRANSITIONS
from app.notifications.telegram import TelegramClient, TelegramError

T = datetime(2026, 11, 27, 4, 0, tzinfo=UTC)


def bar(o: float, h: float, lo: float, c: float, v: float = 10_000, prev: float | None = None) -> Bar:
    return Bar(T, o, h, lo, c, v, prev)


@pytest.mark.parametrize(("side", "otype", "b", "limit", "trigger", "expected"), [
    ("BUY", "MARKET", bar(100, 101, 99, 100), None, None, 100 * 1.0015),
    ("SELL", "MARKET", bar(100, 101, 99, 100), None, None, 100 * 0.9985),
    ("BUY", "LIMIT", bar(99, 101, 98, 100), 100, None, 99 * 1.0015),  # opens below limit → open + slip
    ("BUY", "LIMIT", bar(99.95, 101, 98, 100), 100, None, 100),  # open + slip capped at the limit
    ("BUY", "LIMIT", bar(101, 102, 99.5, 100), 100, None, 100),  # trades down through the limit
    ("BUY", "LIMIT", bar(101, 102, 100.5, 101), 100, None, None),  # never reaches the limit
    ("SELL", "LIMIT", bar(111, 112, 110, 111), 110, None, max(111 * 0.9985, 110)),
    ("SELL", "LIMIT", bar(105, 110.5, 104, 108), 110, None, 110),
    ("SELL", "LIMIT", bar(105, 109, 104, 108), 110, None, None),
    ("SELL", "SL-M", bar(90, 91, 89, 90), None, 95, 90 * 0.9985),  # gap through the stop
    ("SELL", "SL-M", bar(100, 101, 94, 96), None, 95, 95 * 0.9985),
    ("SELL", "SL-M", bar(100, 101, 96, 98), None, 95, None),
    ("BUY", "SL-M", bar(106, 107, 105, 106), None, 105, 106 * 1.0015),
    ("BUY", "SL-M", bar(100, 106, 99, 104), None, 105, 105 * 1.0015),
    ("BUY", "SL-M", bar(100, 104, 99, 103), None, 105, None),
    ("BUY", "SL", bar(100, 104, 99, 103), None, 105, None),  # SL without a limit → no fill
    ("SELL", "SL", bar(100, 101, 94, 96), 93.1, 95, 95 * 0.9985),  # triggered inside the bar
    ("SELL", "SL", bar(94, 95, 92, 93), 93.1, 95, 94 * 0.9985),  # gapped below trigger, open above the limit
    ("SELL", "SL", bar(90, 94, 89, 93), 93.1, 95, 93.1),  # gapped below the limit, trades back up to it
    ("SELL", "SL", bar(90, 92, 89, 91), 93.1, 95, None),  # gapped below the limit, stays below → unfilled
    ("SELL", "SL", bar(100, 101, 96, 98), 93.1, 95, None),  # not triggered
    ("BUY", "SL", bar(100, 106, 99, 104), 107.1, 105, 105 * 1.0015),
    ("BUY", "SL", bar(110, 111, 107, 110), 107.1, 105, 107.1),
    ("BUY", "SL", bar(110, 111, 108.5, 110), 107.1, 105, None),
])
def test_fill_model(side: str, otype: str, b: Bar, limit: float | None, trigger: float | None,
                    expected: float | None) -> None:
    got = fill_price(side, otype, b, 0.0015, limit, trigger)
    assert (got is None and expected is None) or got == pytest.approx(expected)


def test_locked_circuit_blocks_sells_and_capacity() -> None:
    locked = bar(90, 90, 90, 90, prev=100)
    assert locked.locked_down and fill_price("SELL", "SL-M", locked, 0.001, trigger=95) is None
    assert fill_price("BUY", "MARKET", locked, 0.0) == 90
    assert capacity(1000, 2000) == 500 and capacity(100, 2000) == 100 and capacity(10, 3) == 0
    assert slippage(2e9) == 0.0005 and slippage(None) == 0.0015


def test_exit_limit_pricing() -> None:
    from app.monitoring.desk import Desk, tick_floor
    assert tick_floor(460.6) == 460.6 and tick_floor(428.26) == 428.25 and tick_floor(0.01) == 0.05
    desk = Desk.__new__(Desk)
    desk.band = 0.02
    assert desk.sell_limit(470.0) == 460.6 and desk.sell_limit(437.0) == 428.25
    it = SimpleNamespace(reason="stop", limit_price=460.6)
    assert Desk._needs_reprice(it, bar(440, 445, 438, 442))  # type: ignore[arg-type]
    assert not Desk._needs_reprice(it, bar(455, 461, 450, 452))  # type: ignore[arg-type]  # could fill at 460.6
    assert not Desk._needs_reprice(SimpleNamespace(reason="target", limit_price=570.0),  # type: ignore[arg-type]
                                   bar(540, 545, 530, 541))


def test_protective_trigger_prefers_stop() -> None:
    pos = SimpleNamespace(stop=95.0, target=110.0)
    assert protective_trigger(pos, bar(100, 112, 94, 100)) == ("stop", "SL", 95.0)  # type: ignore[arg-type]
    assert protective_trigger(pos, bar(100, 112, 96, 111)) == ("target", "LIMIT", 110.0)  # type: ignore[arg-type]
    assert protective_trigger(pos, bar(100, 105, 96, 101)) is None  # type: ignore[arg-type]
    assert protective_trigger(pos, bar(90, 90, 90, 90, prev=100)) is None  # type: ignore[arg-type]  # locked


def test_state_machine_shape() -> None:
    assert {"FILLED", "CANCELLED", "EXPIRED", "REJECTED"} == TERMINAL
    assert "FILLED" in TRANSITIONS["UNKNOWN"] and "CREATED" not in TRANSITIONS["OPEN"]


def test_order_tag_fits_kite_rules() -> None:
    for _ in range(50):
        t = make_tag(uuid.uuid4())
        assert len(t) == 20 and t.isalnum()


def test_rate_limiter_caps() -> None:
    lim = RateLimiter(fakeredis.FakeRedis())
    assert all(lim.take(T, (3, 100, 1000)) for _ in range(3))
    assert not lim.take(T, (3, 100, 1000))
    assert lim.counts(T) == (3, 3, 3)


def test_telegram_client_scrubs_token() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if "sendMessage" in str(req.url):
            leaked = str(req.url).split("/bot")[1][:12]  # simulate an API error echoing the token
            return httpx.Response(401, json={"ok": False, "description": f"bad token {leaked}"})
        return httpx.Response(200, json={"ok": True, "result": [{"update_id": 5}]})

    c = TelegramClient("123456:SECRETTOKEN", http=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(TelegramError) as ei:
        c.send("1", "hi")
    assert "SECRETTOKEN" not in str(ei.value)
    assert c.updates(None) == [{"update_id": 5}]
    with pytest.raises(TelegramError):
        TelegramClient("")
