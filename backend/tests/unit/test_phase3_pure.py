from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.api.data import series_freshness
from app.core.calendar import TradingCalendar
from app.core.clock import IST
from app.data_quality import checks
from app.data_quality.checks import DailyBar
from app.macro.fred import parse_value, published_at_for
from app.market_data import breadth
from app.market_data.corporate_actions import AppliedAction, adjust, default_published_at, detect

CAL = TradingCalendar.load_dir(Path(__file__).parent.parent / "fixtures" / "calendar")  # synthetic 2031


def bars_from(closes: list[float], start: date = date(2031, 1, 6), vol: int = 1000) -> list[DailyBar]:
    out, d = [], start
    for c in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out.append(DailyBar(d, c, c * 1.01, c * 0.99, c, vol))
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------- gaps & stale


def test_gaps_merge_consecutive_and_respect_holidays() -> None:
    # Mon 6 Jan .. Fri 17 Jan 2031; drop Wed 8 and Thu 9 (consecutive) and Wed 15.
    days = [date(2031, 1, d) for d in (6, 7, 10, 13, 14, 16, 17)]
    found, uncovered = checks.find_gaps(days, CAL, date(2031, 1, 17))
    assert uncovered == []
    assert [(f.subject, f.details["sessions"]) for f in found] == [("2031-01-08", 2), ("2031-01-15", 1)]


def test_gaps_skip_years_without_calendar() -> None:
    found, uncovered = checks.find_gaps([date(2030, 12, 30), date(2031, 1, 2)], CAL, date(2031, 1, 2))
    assert found == [] and uncovered == [2030]


def test_stale_uses_last_completed_session() -> None:
    before_close = datetime(2031, 1, 7, 8, 0, tzinfo=UTC)  # 13:30 IST Tue → last completed = Mon 6
    after_close = datetime(2031, 1, 7, 10, 30, tzinfo=UTC)  # 16:00 IST Tue → Tue 7
    assert checks.find_stale(date(2031, 1, 6), CAL, before_close) is None
    f = checks.find_stale(date(2031, 1, 6), CAL, after_close)
    assert f is not None and f.details["expected"] == "2031-01-07"


def test_stale_unknown_without_calendar() -> None:
    assert checks.find_stale(date(2029, 1, 1), CAL, datetime(2029, 6, 1, tzinfo=UTC)) is None


# ---------------------------------------------------------------- outliers, streaks, cross


def test_outlier_flags_and_labels_split() -> None:
    closes = [100 + (i % 3) * 0.5 for i in range(40)] + [50.4, 50.6]
    found = checks.find_outliers(bars_from(closes))
    assert len(found) == 1
    assert found[0].details["possible_corporate_action"] == "split 1:2 or bonus 1:1"


def test_normal_volatility_not_flagged() -> None:
    closes = [100 * (1 + 0.01 * ((-1) ** i)) for i in range(80)]
    assert checks.find_outliers(bars_from(closes)) == []


def test_streaks() -> None:
    b = bars_from([100.0] * 10)
    b = [DailyBar(x.date, 100, 100, 100, 100, 0 if 2 <= i <= 7 else 10) for i, x in enumerate(b)]
    kinds = {(f.check, f.details["sessions"]) for f in checks.find_streaks(b)}
    assert ("zero_volume", 6) in kinds and ("flat_bars", 10) in kinds


def test_cross_check_tolerance() -> None:
    d1, d2 = date(2031, 1, 6), date(2031, 1, 7)
    found = checks.cross_check({d1: 100.0, d2: 100.0}, {d1: 100.3, d2: 101.0})
    assert [f.subject for f in found] == ["2031-01-07"]


# ---------------------------------------------------------------- corporate actions


def test_detect_split_and_bonus() -> None:
    b = bars_from([100.0] * 5 + [50.2] * 3 + [33.5] * 3)
    cands = detect(b)
    assert [(c.label, c.ex_date) for c in cands] == [
        ("split 1:2 or bonus 1:1", b[5].date), ("bonus 1:2", b[8].date)]


def test_adjust_is_point_in_time() -> None:
    b = bars_from([100.0] * 3 + [50.0] * 3)
    ex = b[3].date
    act = AppliedAction(ex, 0.5, default_published_at(ex))
    before_known = adjust(b, [act], datetime.combine(ex, datetime.min.time(), IST))
    after_known = adjust(b, [act], datetime.combine(ex, datetime.min.time(), IST) + timedelta(hours=10))
    assert [x.close for x in before_known] == [100.0] * 3 + [50.0] * 3  # not yet public → raw
    assert [x.close for x in after_known] == [50.0] * 6
    assert after_known[0].volume == 2000  # volume scaled inversely


@given(st.lists(st.floats(min_value=1, max_value=1e5), min_size=2, max_size=60),
       st.sampled_from([0.5, 0.2, 0.1, 2 / 3, 10.0]))
def test_adjust_removes_the_jump(closes: list[float], factor: float) -> None:
    ex_i = len(closes) // 2
    raw = [c if i < ex_i else c * factor for i, c in enumerate(closes)]
    b = bars_from(raw)
    act = AppliedAction(b[ex_i].date, factor, datetime(2000, 1, 1, tzinfo=UTC))
    adj = adjust(b, [act], datetime(2100, 1, 1, tzinfo=UTC))
    for a, c in zip(adj, closes, strict=True):
        assert a.close == pytest.approx(c * factor, rel=1e-9)


# ---------------------------------------------------------------- macro


def test_fred_value_parsing_and_pit() -> None:
    assert parse_value(".") is None and parse_value("4.25") == 4.25
    assert published_at_for(date(2026, 11, 24), date(2026, 11, 24), "obs_lag", 1) == datetime(
        2026, 11, 25, 14, 0, tzinfo=UTC)
    assert published_at_for(date(2026, 9, 1), date(2026, 10, 15), "vintage", 0) == datetime(
        2026, 10, 15, 14, 0, tzinfo=UTC)


def test_series_freshness() -> None:
    today = date(2026, 11, 26)
    assert series_freshness("D", date(2026, 11, 24), today) == "fresh"
    assert series_freshness("D", date(2026, 11, 10), today) == "stale"
    assert series_freshness("M", date(2026, 9, 1), today) == "fresh"
    assert series_freshness("M", None, today) == "no_data"


# ---------------------------------------------------------------- breadth


def test_breadth_counts_and_membership() -> None:
    days = [date(2031, 1, d) for d in (6, 7, 8)]
    closes = {1: [(days[0], 10.0), (days[1], 11.0), (days[2], 11.0)],
              2: [(days[0], 10.0), (days[1], 9.0), (days[2], 12.0)],
              3: [(days[0], 10.0), (days[1], 20.0), (days[2], 30.0)]}
    rows = breadth.compute(closes, days, lambda d: ({1, 2}, True))  # token 3 is not a member
    assert [(r.advances, r.declines, r.unchanged, r.members_used) for r in rows] == [(0, 0, 0, 2), (1, 1, 0, 2),
                                                                                     (1, 0, 1, 2)]
    assert rows[0].pct_above_20dma is None  # not enough history


def test_breadth_dma_needs_full_window() -> None:
    days = [date(2031, 1, 1) + timedelta(days=i) for i in range(25)]
    closes = {1: [(d, float(i)) for i, d in enumerate(days)]}  # rising → above its 20DMA once defined
    rows = breadth.compute(closes, days, lambda d: ({1}, True))
    assert rows[18].pct_above_20dma is None and rows[19].pct_above_20dma == 100.0
