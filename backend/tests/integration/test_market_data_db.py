"""Phase 2 integration tests: instruments, point-in-time constituents, backfill (with a fake Kite), candle
precedence, and the Kite login callback state check. No real Kite calls are made here."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_calendar, get_redis
from app.brokers.kite import session as ks
from app.brokers.kite.gateway import KiteIntervalTooLong
from app.core.calendar import TradingCalendar
from app.core.clock import IST, SimulatedClock, set_clock
from app.db.models import BackfillJob, IndexConstituent, Instrument, InstrumentHistory, KiteIntervalLimit
from app.db.session import get_session
from app.market_data import candles as cdl
from app.market_data.backfill import backfill_instrument
from app.market_data.instruments import apply_master
from app.market_data.universe import import_constituents, members_on
from tests.integration.conftest import FIXTURES

pytestmark = pytest.mark.integration
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def _inst(token: int, symbol: str, segment: str = "NSE", itype: str = "EQ", lot: int = 1) -> dict[str, Any]:
    return {"instrument_token": token, "exchange_token": token // 256, "tradingsymbol": symbol, "name": symbol,
            "exchange": "NSE", "segment": segment, "instrument_type": itype, "lot_size": lot, "tick_size": 0.05,
            "expiry": "", "strike": 0.0, "last_price": 0.0}


def test_instrument_master_insert_change_and_delist(db: Session) -> None:
    rows = [_inst(1000 + i, f"SYM{i}") for i in range(20)] + [_inst(256265, "NIFTY 50", "INDICES", "EQ")]
    r1 = apply_master(db, "NSE", rows, NOW)
    db.commit()
    assert r1.inserted == 21 and r1.delisted == 0

    rows2 = [_inst(1000 + i, f"SYM{i}") for i in range(19)] + [_inst(256265, "NIFTY 50", "INDICES", "EQ")]
    rows2[0]["tradingsymbol"] = "SYM0NEW"
    r2 = apply_master(db, "NSE", rows2, NOW + timedelta(days=1))
    db.commit()
    assert r2.changed == 1 and r2.delisted == 1
    assert db.get(Instrument, 1019).delisted_at is not None  # type: ignore[union-attr]
    assert db.get(Instrument, 1000).tradingsymbol == "SYM0NEW"  # type: ignore[union-attr]
    assert db.scalar(select(func.count()).select_from(InstrumentHistory)) == 1

    r3 = apply_master(db, "NSE", rows2[:5], NOW + timedelta(days=2))  # truncated download
    db.commit()
    assert r3.delisted == 0 and r3.warnings


def test_constituents_point_in_time(db: Session, tmp_path: Path) -> None:
    for i, sym in enumerate(["AAA", "BBB", "CCC", "DDD"]):
        fields = {k: v for k, v in _inst(5000 + i, sym).items() if k not in ("last_price", "expiry", "strike")}
        db.merge(Instrument(**fields, first_seen_at=NOW, last_seen_at=NOW))
    db.commit()
    f1 = tmp_path / "v1.csv"
    f1.write_text("Company Name,Industry,Symbol,Series,ISIN Code\nA Ltd,X,AAA,EQ,INE1\nB Ltd,X,BBB,EQ,INE2\n"
                  "C Ltd,Y,CCC,EQ,INE3\nZ Ltd,Y,ZZZ,EQ,INE9\n", encoding="utf-8")
    r1 = import_constituents(db, "TEST IDX", f1, "https://example.test/v1", date(2026, 6, 1), "PAPER")
    db.commit()
    assert r1.added == 4 and r1.unresolved == ["ZZZ"]

    f2 = tmp_path / "v2.csv"
    f2.write_text("Company Name,Industry,Symbol,Series,ISIN Code\nA Ltd,X,AAA,EQ,INE1\nD Ltd,X,DDD,EQ,INE4\n",
                  encoding="utf-8")
    r2 = import_constituents(db, "TEST IDX", f2, "https://example.test/v2", date(2026, 9, 1), "PAPER")
    db.commit()
    assert r2.added == 1 and r2.removed == 3

    before = {s for s, _ in members_on(db, "TEST IDX", date(2026, 7, 15))}
    after = {s for s, _ in members_on(db, "TEST IDX", date(2026, 10, 1))}
    assert before == {"AAA", "BBB", "CCC"}  # ZZZ never resolved to an instrument
    assert after == {"AAA", "DDD"}
    closed = db.scalars(select(IndexConstituent).where(IndexConstituent.tradingsymbol == "BBB")).one()
    assert closed.valid_to == date(2026, 8, 31)


class FakeHistoricalGateway:
    """Rejects ranges longer than ``limit_days`` like Kite does; returns one daily bar per weekday."""

    def __init__(self, limit_days: int) -> None:
        self.limit_days = limit_days
        self.calls: list[tuple[datetime, datetime]] = []

    def historical(self, token: int, start: datetime, end: datetime, interval: str, oi: bool = False) -> list[Any]:
        if end - start > timedelta(days=self.limit_days):
            raise KiteIntervalTooLong("interval exceeds max limit")
        self.calls.append((start, end))
        out = []
        d = start.astimezone(IST).date()
        while datetime.combine(d, datetime.min.time(), IST) <= end:
            if d.weekday() < 5:
                out.append({"date": datetime.combine(d, datetime.min.time(), IST), "open": 100, "high": 101,
                            "low": 99, "close": 100.5, "volume": 1000})
            d += timedelta(days=1)
        return out


def test_backfill_measures_limit_stores_closed_bars_and_resumes(db: Session) -> None:
    set_clock(SimulatedClock(datetime(2026, 11, 25, 6, 0, tzinfo=UTC)))  # 11:30 IST: today's daily bar is open
    gw = FakeHistoricalGateway(limit_days=600)
    start = datetime(2024, 1, 1, tzinfo=UTC)
    res = backfill_instrument(db, gw, 777, "day", start, datetime(2026, 11, 25, 6, 0, tzinfo=UTC), "test")  # type: ignore[arg-type]
    assert res.status == "done" and res.rows > 0
    assert res.dropped.get("not_closed") == 1  # 25 Nov bar not final until 15:30 IST
    limit = db.get(KiteIntervalLimit, "day")
    assert limit is not None and limit.max_days <= 600  # halved from the 2000-day default
    last = cdl.latest_ts(db, 777, "day")
    assert last is not None and last.astimezone(IST).date() == date(2026, 11, 24)
    job = db.scalars(select(BackfillJob).order_by(BackfillJob.id.desc())).first()
    assert job is not None and job.status == "done"

    # Next day, incremental run only fetches from the last stored bar.
    set_clock(SimulatedClock(datetime(2026, 11, 26, 11, 0, tzinfo=UTC)))
    gw.calls.clear()
    backfill_instrument(db, gw, 777, "day", start, datetime(2026, 11, 26, 11, 0, tzinfo=UTC), "test")  # type: ignore[arg-type]
    assert len(gw.calls) == 1 and gw.calls[0][0] == last
    assert cdl.latest_ts(db, 777, "day").astimezone(IST).date() == date(2026, 11, 26)  # type: ignore[union-attr]


def test_live_bars_never_overwrite_historical(db: Session) -> None:
    t = datetime(2026, 11, 25, 3, 45, tzinfo=UTC)
    cdl.upsert(db, 42, "minute", [cdl.Candle(t, 10, 11, 9, 10.5, 100)], source="kite_hist")
    cdl.upsert(db, 42, "minute", [cdl.Candle(t, 1, 1, 1, 1, 1)], source="kite_ws")
    cdl.upsert(db, 42, "minute", [cdl.Candle(t + timedelta(minutes=1), 5, 5, 5, 5, 5)], source="kite_ws")
    cdl.upsert(db, 42, "minute", [cdl.Candle(t + timedelta(minutes=1), 6, 6, 6, 6, 6)], source="kite_hist")
    db.commit()
    rows = db.execute(text(
        "SELECT ts, close, source FROM candles_intraday WHERE instrument_token=42 ORDER BY ts")).all()
    assert [(r.close, r.source) for r in rows] == [(10.5, "kite_hist"), (6.0, "kite_hist")]


@pytest.fixture
def client(engine: Engine) -> Iterator[tuple[TestClient, fakeredis.FakeRedis]]:
    from app.main import create_app

    maker = sessionmaker(bind=engine)

    def _session() -> Iterator[Session]:
        s = maker()
        try:
            yield s
            s.commit()
        finally:
            s.close()

    r = fakeredis.FakeRedis()
    app = create_app()
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_redis] = lambda: r
    app.dependency_overrides[get_calendar] = lambda: TradingCalendar.load_dir(FIXTURES)
    yield TestClient(app, follow_redirects=False), r


def test_kite_callback_rejects_missing_or_reused_state(client: tuple[TestClient, fakeredis.FakeRedis]) -> None:
    c, r = client
    bad = c.get("/api/kite/callback", params={"request_token": "abc", "state": "forged"})
    assert bad.status_code == 303 and "reason=state" in bad.headers["location"]
    state = ks.create_login_state(r)
    ks.consume_login_state(r, state)
    reused = c.get("/api/kite/callback", params={"request_token": "abc", "state": state})
    assert "reason=state" in reused.headers["location"]


def test_session_store_supersedes_and_encrypts(db: Session) -> None:
    set_clock(SimulatedClock(datetime(2026, 11, 26, 3, 0, tzinfo=UTC)))
    s1 = ks.store_session(db, "k" * 40, "AB1234", "token-one", None, "PAPER")
    s2 = ks.store_session(db, "k" * 40, "AB1234", "token-two", None, "PAPER")
    db.commit()
    assert "token" not in s2.access_token_enc
    assert ks.active_session(db).id == s2.id  # type: ignore[union-attr]
    db.refresh(s1)
    assert s1.invalidated_at is not None
    set_clock(SimulatedClock(datetime(2026, 11, 27, 0, 31, tzinfo=UTC)))  # 06:01 IST next day
    assert ks.active_session(db) is None
