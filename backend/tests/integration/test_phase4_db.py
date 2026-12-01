"""Phase 4 integration: technical snapshots, breadth → regime history, sector metrics and the market API."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import current_user
from app.core.clock import IST, SimulatedClock, set_clock
from app.db.models import IndexConstituent, Instrument, Regime, SectorMetric, TechnicalSnapshot, User
from app.db.session import get_session
from app.macro import regime
from app.market_data import breadth
from app.market_data import candles as cdl
from app.sectors import metrics as sectors
from app.technical import runner as tech

pytestmark = pytest.mark.integration
N = 320


def bdays(n: int, start: date = date(2030, 1, 1)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = bdays(N)


def add_instrument(db: Session, token: int, symbol: str, segment: str = "NSE") -> None:
    now = datetime(2030, 1, 1, tzinfo=UTC)
    db.merge(Instrument(instrument_token=token, exchange_token=token, tradingsymbol=symbol, name=symbol,
                        exchange="NSE", segment=segment, instrument_type="EQ", lot_size=1, tick_size=0.05,
                        first_seen_at=now, last_seen_at=now))


def add_closes(db: Session, token: int, closes: np.ndarray) -> None:
    cdl.upsert(db, token, "day", [
        cdl.Candle(datetime.combine(d, datetime.min.time(), IST).astimezone(UTC), c * 0.999, c * 1.01, c * 0.99, c,
                   10_000) for d, c in zip(DAYS, closes.tolist(), strict=True)], source="kite_hist")


@pytest.fixture(scope="module")
def seeded(engine: Engine) -> None:
    rng = np.random.default_rng(11)
    with sessionmaker(bind=engine)() as db:
        add_instrument(db, 256265, "NIFTY 50", "INDICES")
        add_instrument(db, 264969, "INDIA VIX", "INDICES")
        add_instrument(db, 259849, "NIFTY IT", "INDICES")
        add_closes(db, 256265, 18000 * np.exp(np.cumsum(0.0008 + rng.normal(0, 0.008, N))))
        add_closes(db, 264969, 14 + np.abs(rng.normal(0, 2, N)))
        add_closes(db, 259849, 30000 * np.exp(np.cumsum(0.0015 + rng.normal(0, 0.01, N))))
        for i, (tok, drift) in enumerate(((7001, 0.002), (7002, -0.001), (7003, 0.0005))):
            add_instrument(db, tok, f"STK{i}")
            add_closes(db, tok, 500 * np.exp(np.cumsum(drift + rng.normal(0, 0.012, N))))
            db.add(IndexConstituent(index_name="NIFTY 500", tradingsymbol=f"STK{i}", instrument_token=tok,
                                    industry="Information Technology" if i < 2 else "Financial Services",
                                    valid_from=DAYS[0], valid_to=None, source="https://example.test",
                                    published_at=DAYS[0]))
        db.commit()


def test_analytics_pipeline(seeded: None, db: Session) -> None:
    set_clock(SimulatedClock(datetime.combine(DAYS[-1], datetime.min.time(), IST).astimezone(UTC)
                             + timedelta(hours=14)))
    assert tech.run(db, [7001, 7002, 7003, 256265], DAYS[-1]) == 4
    assert breadth.run(db, "NIFTY 500", DAYS[0], DAYS[-1]) > 0
    sec = sectors.run(db, ["NIFTY IT", "NIFTY NOT REAL"], "NIFTY 500", DAYS[200], DAYS[-1])
    n_reg = regime.run(db, DAYS[210], DAYS[-1], "NIFTY 500")
    db.commit()

    assert sec["sectors"] > 0 and sec["unresolved"] == 1 and sec["industries"] > 0
    assert n_reg == len(DAYS) - 210
    snaps = db.scalars(select(TechnicalSnapshot).where(TechnicalSnapshot.date == DAYS[-1])).all()
    ranks = sorted(s.rs_rank for s in snaps if s.rs_rank is not None)
    assert ranks[0] == 0.0 and ranks[-1] == 100.0
    last = db.get(Regime, DAYS[-1])
    assert last is not None and last.trend in regime.TRENDS and last.overlay == "unknown"  # no FRED data seeded
    assert last.inputs["pct_above_50dma"] is not None
    q = db.scalar(select(SectorMetric.quadrant).where(SectorMetric.sector == "NIFTY IT", SectorMetric.date == DAYS[-1]))
    assert q in ("leading", "weakening", "lagging", "improving")
    # History rebuild is idempotent (upserts, no duplicates).
    regime.run(db, DAYS[210], DAYS[-1], "NIFTY 500")
    db.commit()
    assert db.scalar(select(func.count()).select_from(Regime)) == n_reg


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
    app.dependency_overrides[current_user] = lambda: User(id=1, username="t", password_hash="x", totp_secret_enc="x")
    yield TestClient(app, headers={"x-nexus-request": "1"})


def test_market_api(client: TestClient) -> None:
    set_clock(SimulatedClock(datetime.combine(DAYS[-1], datetime.min.time(), IST).astimezone(UTC)
                             + timedelta(hours=14)))
    rg = client.get("/api/market/regime", params={"days": 3000}).json()
    assert rg["latest"]["date"] == DAYS[-1].isoformat() and rg["latest"]["narrative"]
    assert len(rg["history"]) > 50
    sec = client.get("/api/market/sectors").json()
    assert sec["sectors"][0]["sector"] == "NIFTY IT" and sec["sectors"][0]["tail"]
    assert sec["industries"]
    lst = client.get("/api/market/technical").json()
    assert {i["symbol"] for i in lst["items"]} == {"STK0", "STK1", "STK2"}  # indices excluded from the stock list
    one = client.get("/api/market/technical/STK0").json()
    assert one["engine_version"] == "tech-1.0" and "rsi14" in one["values"]
    assert client.get("/api/market/technical/NOPE").status_code == 404
