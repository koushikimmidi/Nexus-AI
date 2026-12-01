import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import fakeredis
import pytest
from kiteconnect import exceptions as kex

from app.brokers.kite.gateway import (
    KiteError,
    KiteGateway,
    KiteIntervalTooLong,
    KiteSessionExpired,
    KiteUnavailable,
)
from app.brokers.kite.session import consume_login_state, create_login_state, login_url, next_expiry
from app.core.clock import IST
from app.core.ratelimit import TokenBucket

APP = Path(__file__).resolve().parents[2] / "app"


class FakeTime:
    def __init__(self) -> None:
        self.t = 0.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.t += s


def test_token_bucket_spaces_calls() -> None:
    ft = FakeTime()
    b = TokenBucket(2.0, capacity=1, clock=ft.clock, sleep=ft.sleep)
    for _ in range(5):
        b.acquire()
    assert ft.t == pytest.approx(2.0)  # 1 immediate + 4 more at 2/s


class FakeKite:
    def __init__(self, behaviour: list[Any]) -> None:
        self.behaviour = behaviour
        self.calls: list[tuple[Any, ...]] = []

    def set_access_token(self, _: str) -> None:
        pass

    def _next(self) -> Any:
        b = self.behaviour.pop(0)
        if isinstance(b, Exception):
            raise b
        return b

    def holdings(self) -> Any:
        self.calls.append(("holdings",))
        return self._next()

    def historical_data(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(("historical", *args))
        return self._next()


def _gw(behaviour: list[Any]) -> tuple[KiteGateway, FakeKite, FakeTime]:
    ft = FakeTime()
    fk = FakeKite(behaviour)
    return KiteGateway("key", "tok", client=fk, sleep=ft.sleep), fk, ft


def test_retries_network_errors_then_succeeds() -> None:
    gw, fk, _ = _gw([kex.NetworkException("boom"), kex.NetworkException("boom"), [{"x": 1}]])
    assert gw.holdings() == [{"x": 1}]
    assert len(fk.calls) == 3


def test_gives_up_after_max_retries() -> None:
    gw, _, _ = _gw([kex.NetworkException("x")] * 4)
    with pytest.raises(KiteUnavailable):
        gw.holdings()


def test_token_exception_is_not_retried() -> None:
    gw, fk, _ = _gw([kex.TokenException("expired")])
    with pytest.raises(KiteSessionExpired):
        gw.holdings()
    assert len(fk.calls) == 1


def test_interval_too_long_is_typed() -> None:
    gw, _, _ = _gw([kex.InputException("interval exceeds max limit: 60 days")])
    with pytest.raises(KiteIntervalTooLong):
        gw.historical(1, datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 6, 1, tzinfo=UTC), "minute")


def test_other_input_errors_are_plain_kite_errors() -> None:
    gw, _, _ = _gw([kex.InputException("invalid token")])
    with pytest.raises(KiteError) as ei:
        gw.holdings()
    assert not isinstance(ei.value, KiteIntervalTooLong)


def test_historical_sends_naive_ist() -> None:
    gw, fk, _ = _gw([[]])
    gw.historical(5, datetime(2026, 11, 25, 3, 45, tzinfo=UTC), datetime(2026, 11, 25, 10, 0, tzinfo=UTC), "minute")
    _, token, s, e, interval = fk.calls[0]
    assert token == 5 and interval == "minute"
    assert s == datetime(2026, 11, 25, 9, 15) and e == datetime(2026, 11, 25, 15, 30)


def test_kite_write_endpoints_only_in_the_orders_module() -> None:
    """Phase 15: Kite's write endpoints are called only from app/brokers/kite/orders.py (which never retries a write),
    and only the live broker/desk modules use that wrapper. The read gateway has no order methods."""
    sdk_writes = re.compile(r"_kite\.(place_order|modify_order|cancel_order|exit_order|place_autoslice_order|"
                            r"place_gtt|modify_gtt|delete_gtt)\b")
    callers = sorted(p.relative_to(APP).as_posix() for p in APP.rglob("*.py")
                     if sdk_writes.search(p.read_text(encoding="utf-8")))
    assert callers == ["brokers/kite/orders.py"]
    wrapper = re.compile(r"\bKiteOrders\b|\.orders\.(place|cancel|place_gtt|modify_gtt|delete_gtt)\(")
    users = {p.relative_to(APP).parts[0] for p in APP.rglob("*.py") if wrapper.search(p.read_text(encoding="utf-8"))}
    assert users <= {"brokers", "live"}
    assert not [m for m in dir(KiteGateway) if "order" in m.lower() or "gtt" in m.lower()]


@pytest.mark.parametrize(
    ("login_ist", "expected_ist"),
    [
        (datetime(2026, 11, 26, 8, 30, tzinfo=IST), datetime(2026, 11, 27, 6, 0, tzinfo=IST)),
        (datetime(2026, 11, 26, 5, 59, tzinfo=IST), datetime(2026, 11, 26, 6, 0, tzinfo=IST)),
        (datetime(2026, 11, 26, 6, 0, tzinfo=IST), datetime(2026, 11, 27, 6, 0, tzinfo=IST)),
        (datetime(2026, 11, 26, 23, 50, tzinfo=IST), datetime(2026, 11, 27, 6, 0, tzinfo=IST)),
    ],
)
def test_token_expiry_is_next_0600_ist(login_ist: datetime, expected_ist: datetime) -> None:
    assert next_expiry(login_ist.astimezone(UTC)) == expected_ist


def test_login_state_is_single_use_and_round_trips_through_url() -> None:
    r = fakeredis.FakeRedis()
    state = create_login_state(r)
    url = login_url("myapikey", state)
    q = parse_qs(urlparse(url).query)
    assert q["api_key"] == ["myapikey"] and q["v"] == ["3"]
    assert parse_qs(unquote(q["redirect_params"][0]))["state"] == [state]
    assert consume_login_state(r, state) is True
    assert consume_login_state(r, state) is False
    assert consume_login_state(r, "forged") is False
