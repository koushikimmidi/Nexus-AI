"""Phase 3 integration: DQ incidents lifecycle, corporate-action confirmation + PIT adjustment, breadth, FRED storage
with point-in-time reads. Uses the synthetic 2031 calendar fixture and a mocked FRED transport (no network)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import current_user, get_calendar
from app.core.calendar import TradingCalendar
from app.core.clock import IST, SimulatedClock, set_clock
from app.data_quality.runner import load_daily, run_daily_checks, symbol_data_ok
from app.db.models import (
    CorporateAction,
    DataQualityIncident,
    IndexConstituent,
    MacroObservation,
    MarketBreadth,
    User,
    candles_1d,
)
from app.db.session import get_session
from app.macro.fred import FredClient, SeriesConfig
from app.macro.store import refresh_series, value_as_of
from app.market_data import breadth
from app.market_data import candles as cdl
from app.market_data.corporate_actions import AdjustmentUnavailable, adjusted_bars
from tests.integration.conftest import FIXTURES

pytestmark = pytest.mark.integration
CAL = TradingCalendar.load_dir(FIXTURES)


def trading_days(n: int, start: date = date(2031, 1, 6)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if CAL.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def seed(db: Session, token: int, days: list[date], closes: list[float]) -> None:
    candles = [cdl.Candle(datetime.combine(d, datetime.min.time(), IST).astimezone(UTC), c, c * 1.01, c * 0.99, c,
                          1000) for d, c in zip(days, closes, strict=True)]
    cdl.upsert(db, token, "day", candles, source="kite_hist")


def test_dq_lifecycle_create_dedup_resolve(db: Session) -> None:
    days = trading_days(45)
    set_clock(SimulatedClock(datetime.combine(days[-1], datetime.min.time(), IST).astimezone(UTC)
                             + timedelta(hours=12)))  # 12:00 UTC = 17:30 IST, after close
    closes = [100.0 + (i % 3) * 0.4 for i in range(40)] + [50.3] * 5  # split-like drop on day 41
    keep = [d for i, d in enumerate(days) if i not in (20, 21)]  # two-session gap
    seed(db, 9001, keep, [c for i, c in enumerate(closes) if i not in (20, 21)])
    db.commit()

    s1 = run_daily_checks(db, CAL, [9001], scope="t", lookback_days=400)
    db.commit()
    assert s1.findings.get("gap") == 1 and s1.findings.get("outlier") == 1 and s1.ca_candidates == 1
    ok, _reasons = symbol_data_ok(db, 9001)
    assert ok  # a 2-session gap is "warn"; only "error" blocks

    s2 = run_daily_checks(db, CAL, [9001], scope="t", lookback_days=400)
    db.commit()
    assert s2.new_incidents == 0  # deduplicated
    assert db.scalar(select(func.count()).select_from(DataQualityIncident).where(
        DataQualityIncident.instrument_token == 9001)) == 2

    seed(db, 9001, [days[20], days[21]], [closes[20], closes[21]])  # fill the gap
    db.commit()
    s3 = run_daily_checks(db, CAL, [9001], scope="t", lookback_days=400)
    db.commit()
    gap = db.scalars(select(DataQualityIncident).where(DataQualityIncident.check_name == "gap",
                                                       DataQualityIncident.instrument_token == 9001)).one()
    assert gap.status == "resolved" and s3.resolved >= 1


@pytest.fixture
def client(engine: Engine) -> Iterator[TestClient]:
    from app.main import create_app

    maker = sessionmaker(bind=engine)

    def _session() -> Iterator[Session]:
        s = maker()
        try:
            yield s
            s.commit()
        finally:
            s.close()

    app = create_app()
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_calendar] = lambda: CAL
    app.dependency_overrides[current_user] = lambda: User(id=1, username="tester", password_hash="x",
                                                          totp_secret_enc="x")
    yield TestClient(app, headers={"x-nexus-request": "1"})


def test_corporate_action_confirm_and_pit_adjustment(client: TestClient, engine: Engine) -> None:
    maker = sessionmaker(bind=engine)
    with maker() as db:
        cand = db.scalars(select(CorporateAction).where(CorporateAction.instrument_token == 9001)).one()
        ex = cand.ex_date
    listed = client.get("/api/data/corporate-actions").json()
    assert any(c["id"] == cand.id for c in listed)

    bad = client.post(f"/api/data/corporate-actions/{cand.id}/decide",
                      json={"confirm": True, "announced_on": (ex + timedelta(days=1)).isoformat()})
    assert bad.status_code == 409  # announcement after ex-date is impossible
    announced = ex - timedelta(days=10)
    r = client.post(f"/api/data/corporate-actions/{cand.id}/decide",
                    json={"confirm": True, "announced_on": announced.isoformat()})
    assert r.status_code == 200 and r.json()["status"] == "confirmed"
    again = client.post(f"/api/data/corporate-actions/{cand.id}/decide", json={"confirm": False})
    assert again.status_code == 409

    with maker() as db:
        bars = load_daily(db, 9001)
        with pytest.raises(AdjustmentUnavailable):
            adjusted_bars(db, 9001, bars, datetime(2032, 1, 1, tzinfo=UTC), "unknown")
        before = adjusted_bars(db, 9001, bars, datetime.combine(announced - timedelta(days=1),
                                                                datetime.min.time(), IST), "no")
        after = adjusted_bars(db, 9001, bars, datetime(2032, 1, 1, tzinfo=UTC), "no")
    assert before[0].close == bars[0].close  # not public yet
    assert after[0].close == pytest.approx(bars[0].close * 0.5)


def test_breadth_run_stores_rows(db: Session) -> None:
    days = trading_days(30)
    db.execute(delete(MarketBreadth))
    for i, tok in enumerate((9101, 9102, 9103)):
        seed(db, tok, days, [100.0 + (j * (1 if i != 1 else -1)) for j in range(len(days))])
        db.add(IndexConstituent(index_name="BR TEST", tradingsymbol=f"T{tok}", instrument_token=tok,
                                valid_from=days[0], valid_to=None, source="https://example.test", published_at=days[0]))
    db.commit()
    set_clock(SimulatedClock(datetime(2031, 3, 1, tzinfo=UTC)))
    n = breadth.run(db, "BR TEST", days[0], days[-1])
    db.commit()
    assert n == len(days)
    last = db.get(MarketBreadth, ("BR TEST", days[-1]))
    assert last is not None and (last.advances, last.declines) == (2, 1) and last.membership_point_in_time
    assert last.pct_above_20dma == pytest.approx(200 / 3)


def _fred_transport() -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.params["api_key"] == "test-key"
        if req.url.path.endswith("/series"):
            return httpx.Response(200, json={"seriess": [{"title": "Test CPI", "units": "Index",
                                                          "frequency_short": "M"}]})
        obs = [  # Sept value first published 2031-10-15 as 100, revised 2031-11-15 to 101; Oct published 2031-11-15
            {"date": "2031-09-01", "realtime_start": "2031-10-15", "value": "100"},
            {"date": "2031-09-01", "realtime_start": "2031-11-15", "value": "101"},
            {"date": "2031-10-01", "realtime_start": "2031-11-15", "value": "."},
        ]
        return httpx.Response(200, content=json.dumps({"observations": obs}))

    return httpx.MockTransport(handler)


def test_fred_vintages_and_point_in_time_reads(db: Session) -> None:
    client = FredClient("test-key", http=httpx.Client(transport=_fred_transport()), rate_per_sec=1000)
    cfg = SeriesConfig(id="TESTCPI", category="t", pit_method="vintage", lag_days=0, start=date(2031, 1, 1))
    assert refresh_series(db, client, cfg) == 3
    db.commit()

    def at(d: date) -> Any:
        return value_as_of(db, "TESTCPI", datetime.combine(d, datetime.min.time(), UTC) + timedelta(hours=15))

    assert at(date(2031, 10, 14)) is None
    assert at(date(2031, 10, 20)) == (date(2031, 9, 1), 100.0)
    assert at(date(2031, 11, 20)) == (date(2031, 10, 1), None)  # newest obs is "missing" — reported as missing

    # No row returned may have been published after the as-of time.
    for days_ahead in range(0, 60, 3):
        t = datetime(2031, 10, 1, tzinfo=UTC) + timedelta(days=days_ahead)
        latest_pub = db.scalar(select(func.max(MacroObservation.published_at)).where(
            MacroObservation.series_id == "TESTCPI", MacroObservation.published_at <= t))
        got = value_as_of(db, "TESTCPI", t)
        assert (got is None) == (latest_pub is None)


def test_fred_key_never_leaks_in_errors() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text=f"bad request for key {req.url.params['api_key']}")

    client = FredClient("secret-key-123", http=httpx.Client(transport=httpx.MockTransport(handler)), rate_per_sec=1000)
    with pytest.raises(Exception) as ei:
        client.series_info("X")
    assert "secret-key-123" not in str(ei.value)


def test_candles_table_untouched_by_adjustment(db: Session) -> None:
    raw = db.execute(select(candles_1d.c.close).where(candles_1d.c.instrument_token == 9001)
                     .order_by(candles_1d.c.ts).limit(1)).scalar()
    assert raw == pytest.approx(100.0)  # raw prices are never rewritten
