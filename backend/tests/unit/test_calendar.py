from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app.core.calendar import CalendarFile, CalendarUnavailable, TradingCalendar

FIXTURES = Path(__file__).parent.parent / "fixtures" / "calendar"


@pytest.fixture
def cal() -> TradingCalendar:
    return TradingCalendar.load_dir(FIXTURES)


def test_loads_fixture_year(cal: TradingCalendar) -> None:
    assert cal.years == [2031]


def test_weekday_holiday_and_weekend(cal: TradingCalendar) -> None:
    assert not cal.is_trading_day(date(2031, 1, 1))
    assert cal.holiday_name(date(2031, 1, 1)) == "Fixture Holiday A"
    assert cal.is_trading_day(date(2031, 1, 2))  # Thursday
    assert not cal.is_trading_day(date(2031, 1, 4))  # Saturday


def test_special_session_on_weekend(cal: TradingCalendar) -> None:
    s = cal.session(date(2031, 1, 5))
    assert s is not None and s.type == "muhurat" and s.open_ist.hour == 18


def test_next_trading_day_skips_holiday_and_weekend(cal: TradingCalendar) -> None:
    # Fri is a holiday, Sat closed, Sun has a muhurat session
    assert cal.next_trading_day(date(2031, 1, 2)) == date(2031, 1, 5)
    assert cal.next_trading_day(date(2031, 1, 5)) == date(2031, 1, 6)


def test_unknown_year_raises(cal: TradingCalendar) -> None:
    with pytest.raises(CalendarUnavailable):
        cal.is_trading_day(date(2030, 6, 3))


def test_market_open_boundaries(cal: TradingCalendar) -> None:
    # 2031-01-02 regular session 09:15-15:30 IST = 03:45-10:00 UTC
    assert not cal.is_market_open(datetime(2031, 1, 2, 3, 44, tzinfo=UTC))
    assert cal.is_market_open(datetime(2031, 1, 2, 3, 45, tzinfo=UTC))
    assert not cal.is_market_open(datetime(2031, 1, 2, 10, 0, tzinfo=UTC))


def test_rejects_dates_outside_year() -> None:
    with pytest.raises(ValueError):
        CalendarFile.model_validate(
            {
                "exchange": "NSE",
                "year": 2031,
                "source_url": "https://example.test",
                "verified_on": "2026-11-26",
                "regular_session": {"open": "09:15", "close": "15:30"},
                "holidays": [{"date": "2032-01-01", "name": "x"}],
            }
        )


def test_empty_directory_has_no_years(tmp_path: Path) -> None:
    assert TradingCalendar.load_dir(tmp_path).years == []
