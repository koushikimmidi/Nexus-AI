"""Phase 5 integration: registry sync, backtest request → execution → persistence, reproducibility, state gates."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import fakeredis
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import current_user, get_redis
from app.backtesting.service import execute, sync_registry
from app.core.clock import IST, SimulatedClock, set_clock
from app.db.models import Backtest, BacktestTrade, IndexConstituent, Instrument, StrategyState, User
from app.db.session import get_session
from app.market_data import candles as cdl

pytestmark = pytest.mark.integration
N = 700


def bdays(n: int, start: date = date(2023, 1, 2)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = bdays(N)


@pytest.fixture(scope="module")
def seeded(engine: Engine) -> None:
    rng = np.random.default_rng(4)
    now = datetime(2023, 1, 1, tzinfo=UTC)
    with sessionmaker(bind=engine)() as db:
        for i in range(12):
            tok = 8000 + i
            db.merge(Instrument(instrument_token=tok, exchange_token=tok, tradingsymbol=f"BT{i}", name=f"BT{i}",
                                exchange="NSE", segment="NSE", instrument_type="EQ", lot_size=1, tick_size=0.05,
                                first_seen_at=now, last_seen_at=now))
            n = N if i != 11 else 500  # BT11 "delists" early
            c = 800 * np.exp(np.cumsum(0.0006 + rng.normal(0, 0.016, n)))
            o = c * (1 + rng.normal(0, 0.004, n))
            h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.009, n)))
            lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.009, n)))
            v = rng.integers(500_000, 3_000_000, n)
            cdl.upsert(db, tok, "day", [cdl.Candle(datetime.combine(d, datetime.min.time(), IST).astimezone(UTC),
                                                   float(o[k]), float(h[k]), float(lo[k]), float(c[k]), int(v[k]))
                                        for k, d in enumerate(DAYS[:n])], source="kite_hist")
            db.add(IndexConstituent(index_name="BT IDX", tradingsymbol=f"BT{i}", instrument_token=tok,
                                    valid_from=DAYS[0], source="https://example.test", published_at=DAYS[0]))
        db.commit()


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
    app.dependency_overrides[get_redis] = lambda: fakeredis.FakeRedis()
    app.dependency_overrides[current_user] = lambda: User(id=1, username="t", password_hash="x", totp_secret_enc="x")
    yield TestClient(app, headers={"x-nexus-request": "1"})


def test_registry_sync_starts_draft_and_is_idempotent(db: Session) -> None:
    from app.strategies.registry import all_strategies

    assert sync_registry(db) == len(all_strategies())
    db.commit()
    assert sync_registry(db) == 0
    states = set(db.scalars(select(StrategyState.state)).all())
    assert states == {"DRAFT"}
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("UPDATE strategy_states SET state='LIVE'"))
    db.rollback()


def test_backtest_flow_reproducible_and_gates(seeded: None, client: TestClient, engine: Engine) -> None:
    set_clock(SimulatedClock(datetime(2026, 1, 1, tzinfo=UTC)))
    body = {"strategy_id": "volume_breakout", "universe": "BT IDX", "start": DAYS[300].isoformat(),
            "end": DAYS[-1].isoformat(), "kind": "single"}
    assert client.post("/api/backtests", json={**body, "params": {"lookback": 999}}).status_code == 422
    ids = [client.post("/api/backtests", json=body).json()["id"] for _ in range(2)]
    maker = sessionmaker(bind=engine)
    for i in ids:
        with maker() as db:
            execute(db, uuid.UUID(i))
    with maker() as db:
        a, b = (db.get(Backtest, uuid.UUID(i)) for i in ids)
        assert a is not None and b is not None
        assert a.status == "done", a.error
        assert a.result_hash == b.result_hash and a.data_hash == b.data_hash  # reproducible
        assert "SURVIVORSHIP_BIASED" not in a.bias_flags  # membership imported before start → point-in-time
        n_trades = db.scalar(select(func.count()).select_from(BacktestTrade).where(BacktestTrade.backtest_id == a.id))
        assert n_trades == a.metrics["trades"] and n_trades > 0

    detail = client.get(f"/api/backtests/{ids[0]}").json()
    assert detail["equity"] and detail["trade_list"]
    assert detail["metrics"]["expectancy_r"]["n"] == detail["metrics"]["trades"]

    # Gates: OOS_VALIDATED refused before BACKTESTED; BACKTESTED allowed now; OOS needs evidence.
    r = client.post("/api/strategies/volume_breakout/state", json={"state": "OOS_VALIDATED"})
    assert r.status_code == 409
    assert client.post("/api/strategies/volume_breakout/state", json={"state": "BACKTESTED"}).status_code == 200
    g = client.get("/api/strategies/volume_breakout/gates").json()
    assert g["state"] == "BACKTESTED" and g["next"] == "OOS_VALIDATED" and g["unmet"]
    assert client.post("/api/strategies/volume_breakout/state", json={"state": "LIVE"}).status_code == 409


def test_is_oos_creates_children(seeded: None, client: TestClient, engine: Engine) -> None:
    body = {"strategy_id": "ema_9_15_cross", "universe": "BT IDX", "start": DAYS[300].isoformat(),
            "end": DAYS[-1].isoformat(), "kind": "is_oos"}
    bid = client.post("/api/backtests", json=body).json()["id"]
    with sessionmaker(bind=engine)() as db:
        execute(db, uuid.UUID(bid))
    d = client.get(f"/api/backtests/{bid}").json()
    assert d["status"] == "done", d["error"]
    kinds = sorted(c["kind"] for c in d["children"])
    assert kinds == ["is", "oos"]
    is_c, oos_c = sorted(d["children"], key=lambda c: c["kind"])
    assert is_c["end"] < oos_c["start"]
    listed = client.get("/api/backtests").json()
    assert all(x["parent_id"] is None for x in listed)


def test_unknown_universe_fails_cleanly(client: TestClient, engine: Engine) -> None:
    body = {"strategy_id": "trend_pullback", "universe": "NOPE", "start": "2024-01-01", "end": "2025-01-01"}
    bid = client.post("/api/backtests", json=body).json()["id"]
    with sessionmaker(bind=engine)() as db:
        execute(db, uuid.UUID(bid))
        bt = db.get(Backtest, uuid.UUID(bid))
        assert bt is not None and bt.status == "failed" and "no constituents" in (bt.error or "")
