from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.clock import SimulatedClock, get_clock, set_clock, to_ist


def test_system_clock_is_utc_aware() -> None:
    now = get_clock().now()
    assert now.tzinfo is not None and now.utcoffset() == timedelta(0)


def test_simulated_clock_rejects_naive_and_backwards() -> None:
    with pytest.raises(ValueError):
        SimulatedClock(datetime(2026, 1, 1))  # naive on purpose
    c = SimulatedClock(datetime(2026, 1, 1, tzinfo=UTC))
    with pytest.raises(ValueError):
        c.advance(timedelta(seconds=-1))
    with pytest.raises(ValueError):
        c.set(datetime(2025, 12, 31, tzinfo=UTC))


@given(st.lists(st.integers(min_value=0, max_value=10_000), max_size=50))
def test_simulated_clock_monotonic(steps: list[int]) -> None:
    c = SimulatedClock(datetime(2026, 1, 1, tzinfo=UTC))
    last = c.now()
    for s in steps:
        assert c.advance(timedelta(seconds=s)) >= last
        last = c.now()


def test_set_clock_and_ist() -> None:
    set_clock(SimulatedClock(datetime(2026, 1, 1, 3, 45, tzinfo=UTC)))
    assert to_ist(get_clock().now()).strftime("%H:%M") == "09:15"
