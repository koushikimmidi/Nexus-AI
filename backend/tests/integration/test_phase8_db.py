"""Phase 8 integration: Stock Finder gates/rejections, watchlist, research payload, setup stats, signals, audit."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import fakeredis
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import current_user, get_redis
from app.core.clock import IST, SimulatedClock, set_clock
from app.db.models import DataQualityIncident, IndexConstituent, Instrument, User
from app.db.session import get_session
from app.market_data import candles as cdl
from app.technical import runner as tech

pytestmark = pytest.mark.integration


def bdays(n: int, start: date = date(2024, 6, 3)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = bdays(420)


@pytest.fixture(scope="module")
def client(engine: Engine) -> Iterator[TestClient]:
    rng = np.random.default_rng(12)
    now = datetime(2024, 1, 1, tzinfo=UTC)
    maker = sessionmaker(bind=engine)
    with maker() as db:
        db.merge(Instrument(instrument_token=256265, exchange_token=1, tradingsymbol="NIFTY 50", name="NIFTY 50",
                            exchange="NSE", segment="INDICES", instrument_type="EQ", lot_size=1, tick_size=0.05,
                            first_seen_at=now, last_seen_at=now))
        specs = [(4401, "LIQ", 3_000_000), (4402, "THIN", 2_000), (4403, "BADDQ", 3_000_000)]
        for tok, sym, vol in [(256265, "NIFTY 50", 1_000_000), *specs]:
            if tok != 256265:
                db.merge(Instrument(instrument_token=tok, exchange_token=tok, tradingsymbol=sym, name=sym,
                                    exchange="NSE", segment="NSE", instrument_type="EQ", lot_size=1, tick_size=0.05,
                                    first_seen_at=now, last_seen_at=now))
                db.add(IndexConstituent(index_name="NIFTY 500", tradingsymbol=sym, instrument_token=tok,
                                        industry="IT", valid_from=DAYS[0], source="https://example.test",
                                        published_at=DAYS[0]))
            c = 500 * np.exp(np.cumsum(0.0007 + rng.normal(0, 0.014, len(DAYS))))
            cdl.upsert(db, tok, "day", [cdl.Candle(datetime.combine(d, datetime.min.time(), IST).astimezone(UTC),
                                                   float(x) * 0.998, float(x) * 1.01, float(x) * 0.99, float(x), vol)
                                        for d, x in zip(DAYS, c, strict=True)], source="kite_hist")
        db.add(DataQualityIncident(check_name="stale", severity="error", instrument_token=4403, subject="latest",
                                   status="open", first_seen_at=now, last_seen_at=now))
        db.commit()
        set_clock(SimulatedClock(datetime.combine(DAYS[-1], datetime.min.time(), IST).astimezone(UTC)
                                 + timedelta(hours=14)))
        assert tech.run(db, [4401, 4402, 4403], DAYS[-1]) == 3
        db.commit()
        user = User(id=1, username="t", password_hash="x", totp_secret_enc="x")

    def _session() -> Iterator[Session]:
        s = maker()
        try:
            yield s
            s.commit()
        finally:
            s.close()

    from app.main import create_app

    app = create_app()
    r = fakeredis.FakeRedis()
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_redis] = lambda: r
    app.dependency_overrides[current_user] = lambda: user
    yield TestClient(app, headers={"x-nexus-request": "1"})


def test_finder_gates_and_reasons(client: TestClient) -> None:
    f = client.get("/api/finder").json()
    assert f["date"] == DAYS[-1].isoformat()
    assert [p["symbol"] for p in f["passed"]] == ["LIQ"] and f["passed"][0]["shortlisted"]
    rej = {r["symbol"]: r["reasons"] for r in f["rejected"]}
    assert any("liquidity" in x for x in rej["THIN"]) and any("data-quality" in x for x in rej["BADDQ"])
    assert client.get("/api/finder", params={"min_c1": 101}).status_code == 422


def test_watchlist_roundtrip(client: TestClient) -> None:
    assert client.post("/api/watchlist", json={"symbol": "liq", "note": "watch breakout"}).status_code == 201
    assert client.post("/api/watchlist", json={"symbol": "LIQ"}).status_code == 201  # idempotent
    assert [w["symbol"] for w in client.get("/api/watchlist").json()] == ["LIQ"]
    assert client.get("/api/finder").json()["passed"][0]["watchlisted"]
    assert client.delete("/api/watchlist/LIQ").status_code == 204
    assert client.get("/api/watchlist").json() == []
    assert client.post("/api/watchlist", json={"symbol": "NOPE"}).status_code == 404


def test_research_payload_and_setups(client: TestClient) -> None:
    r = client.get("/api/research/LIQ", params={"days": 200}).json()
    assert r["symbol"] == "LIQ" and r["industry"] == "IT" and "NIFTY 500" in r["indexes"]
    c = r["chart"]
    assert c["candles"] and len(c["candles"]) == len(c["volume"]) and c["ema200"]
    assert c["candles"][-1]["time"] == DAYS[-1].isoformat()
    assert r["technical"]["engine_version"] == "tech-1.0"
    assert r["unavailable"]["earnings_call_analysis"].startswith("needs")
    s1 = client.get("/api/research/LIQ/setups").json()
    from app.strategies.registry import all_strategies

    assert len(s1["results"]) == len(all_strategies()) and all("sample_status" in x for x in s1["results"])
    assert client.get("/api/research/LIQ/setups").json() == s1  # cached
    assert client.get("/api/research/NOPE").status_code == 404


def test_signals_and_audit(client: TestClient) -> None:
    assert client.get("/api/signals").json() == []
    v = client.get("/api/audit/verify").json()
    assert v["intact"] and v["first_broken_id"] is None
    assert isinstance(client.get("/api/audit", params={"q": "login"}).json(), list)
