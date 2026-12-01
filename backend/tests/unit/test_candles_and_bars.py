from datetime import UTC, datetime, timedelta
from itertools import pairwise

from hypothesis import given
from hypothesis import strategies as st

from app.core.clock import IST
from app.market_data.backfill import chunks
from app.market_data.bars import MinuteBarBuilder
from app.market_data.candles import Candle, bar_end, closed_valid, parse_kite_rows, to_utc, validate
from app.market_data.stream import tick_time


def test_to_utc_treats_naive_as_ist() -> None:
    assert to_utc(datetime(2026, 11, 25, 9, 15)) == datetime(2026, 11, 25, 3, 45, tzinfo=UTC)
    assert to_utc(datetime(2026, 11, 25, 9, 15, tzinfo=IST)) == datetime(2026, 11, 25, 3, 45, tzinfo=UTC)


def test_bar_end() -> None:
    start = datetime(2026, 11, 25, 3, 45, tzinfo=UTC)
    assert bar_end(start, "15minute") == start + timedelta(minutes=15)
    day = to_utc(datetime(2026, 11, 25, 0, 0, tzinfo=IST))
    assert bar_end(day, "day") == datetime(2026, 11, 25, 10, 0, tzinfo=UTC)  # 15:30 IST


def test_closed_valid_drops_open_and_broken_bars() -> None:
    now = datetime(2026, 11, 25, 4, 0, 30, tzinfo=UTC)
    good = Candle(datetime(2026, 11, 25, 3, 45, tzinfo=UTC), 100, 101, 99, 100.5, 10)
    still_open = Candle(datetime(2026, 11, 25, 4, 0, tzinfo=UTC), 100, 101, 99, 100.5, 10)
    broken = Candle(datetime(2026, 11, 25, 3, 50, tzinfo=UTC), 100, 99, 101, 100, 10)
    kept, dropped = closed_valid([good, still_open, broken], "5minute", now)
    assert kept == [good]
    assert dropped == {"not_closed": 1, "ohlc_inconsistent": 1}


def test_validate() -> None:
    t = datetime(2026, 1, 1, tzinfo=UTC)
    assert validate(Candle(t, 10, 11, 9, 10, 0)) is None
    assert validate(Candle(t, 0, 11, 9, 10, 0)) == "non_positive_price"
    assert validate(Candle(t, 10, 10.5, 9, 11, 0)) == "ohlc_inconsistent"
    assert validate(Candle(t, 10, 11, 9, 10, -1)) == "negative_volume"


def test_parse_kite_rows() -> None:
    rows = [{"date": datetime(2026, 11, 25, 9, 15, tzinfo=IST), "open": 1, "high": 2, "low": 0.5, "close": 1.5,
             "volume": 100}]
    c = parse_kite_rows(rows)[0]
    assert c.ts == datetime(2026, 11, 25, 3, 45, tzinfo=UTC) and c.volume == 100 and c.oi is None


@given(st.integers(min_value=1, max_value=4000), st.integers(min_value=1, max_value=400))
def test_chunks_cover_range_without_gaps_or_overlap(span_days: int, step: int) -> None:
    s = datetime(2020, 1, 1, tzinfo=UTC)
    e = s + timedelta(days=span_days)
    cs = chunks(s, e, step)
    assert cs[0][0] == s and cs[-1][1] == e
    assert all(a[1] == b[0] for a, b in pairwise(cs))
    assert all(b - a <= timedelta(days=step) for a, b in cs)


T0 = datetime(2026, 11, 25, 3, 45, tzinfo=UTC)


def test_bar_builder_ohlcv_and_rollover() -> None:
    b = MinuteBarBuilder()
    assert b.on_tick(1, T0 + timedelta(seconds=1), 100.0, 1000) == []
    b.on_tick(1, T0 + timedelta(seconds=20), 102.0, 1500)
    b.on_tick(1, T0 + timedelta(seconds=40), 99.0, 1800)
    closed = b.on_tick(1, T0 + timedelta(seconds=61), 101.0, 2000)
    assert len(closed) == 1
    tok, c = closed[0]
    assert tok == 1 and c.ts == T0
    assert (c.open, c.high, c.low, c.close) == (100.0, 102.0, 99.0, 99.0)
    assert c.volume == 800  # 1800 - 1000 (first tick's cumulative is the baseline)
    # second bar measures from the previous bar's last cumulative volume
    closed2 = b.flush_due(T0 + timedelta(minutes=2, seconds=3))
    assert closed2[0][1].volume == 200


def test_bar_builder_ignores_late_ticks_and_handles_reset() -> None:
    b = MinuteBarBuilder()
    b.on_tick(1, T0, 100.0, 5000)
    b.on_tick(1, T0 + timedelta(minutes=1), 100.0, 5100)
    assert b.on_tick(1, T0 + timedelta(seconds=30), 1.0, 1) == []  # late tick for a closed minute
    closed = b.on_tick(1, T0 + timedelta(minutes=2), 100.0, 50)   # cumulative reset (new session)
    assert closed[0][1].volume == 100


def test_flush_waits_for_grace() -> None:
    b = MinuteBarBuilder(grace=timedelta(seconds=2))
    b.on_tick(7, T0, 50.0, None)
    assert b.flush_due(T0 + timedelta(seconds=61)) == []
    out = b.flush_due(T0 + timedelta(seconds=62))
    assert out[0][1].volume == 0 and out[0][1].close == 50.0


def test_tick_time_uses_exchange_timestamp_as_utc() -> None:
    received = datetime(2026, 11, 25, 4, 0, tzinfo=UTC)
    assert tick_time({"exchange_timestamp": datetime(2026, 11, 25, 3, 59, 58)}, received) == datetime(
        2026, 11, 25, 3, 59, 58, tzinfo=UTC)
    assert tick_time({}, received) == received
