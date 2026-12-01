"""Phase 6 integration: config versioning + TOTP-gated change, append-only stores, simulator decisions that verify,
point-in-time factor betas, holdings analysis."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import current_user
from app.core.clock import IST, SimulatedClock, SystemClock, set_clock
from app.core.config import get_settings
from app.core.security import encrypt, hash_password, new_totp_secret
from app.db.models import FactorSensitivity, IndexConstituent, Instrument, MacroObservation, RiskDecisionRecord, User
from app.db.session import get_session
from app.market_data import candles as cdl
from app.portfolio.analysis import analyze
from app.portfolio.exposure import compute_betas
from app.risk import config as rcfg
from app.risk import service as risk_service
from app.risk.engine import Holding
from app.risk.signing import verify

pytestmark = pytest.mark.integration


def bdays(n: int, start: date = date(2025, 1, 1)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = bdays(300)
SECRET = new_totp_secret()


@pytest.fixture(scope="module")
def seeded(engine: Engine) -> None:
    rng = np.random.default_rng(6)
    now = datetime(2025, 1, 1, tzinfo=UTC)
    nifty = 22000 * np.exp(np.cumsum(rng.normal(0.0003, 0.009, len(DAYS))))
    usd = 85 * np.exp(np.cumsum(rng.normal(0, 0.003, len(DAYS) + 5)))
    with sessionmaker(bind=engine)() as db:
        db.add(User(username="riskuser", password_hash=hash_password("a-very-long-password"),
                    totp_secret_enc=encrypt(get_settings().secret_key.get_secret_value(), SECRET, "totp")))
        for tok, sym, seg in ((256265, "NIFTY 50", "INDICES"), (6001, "RSKA", "NSE"), (6002, "RSKB", "NSE")):
            db.merge(Instrument(instrument_token=tok, exchange_token=tok, tradingsymbol=sym, name=sym, exchange="NSE",
                                segment=seg, instrument_type="EQ", lot_size=1, tick_size=0.05, first_seen_at=now,
                                last_seen_at=now))
        # RSKA ≈ 1.5 × NIFTY + noise; RSKB tracks USDINR of the previous day (with lag alignment)
        a = np.exp(np.log(nifty) * 1.5 - np.log(nifty[0]) * 1.5 + np.cumsum(rng.normal(0, 0.004, len(DAYS)))) * 500
        usd_by_day = {d: usd[i] for i, d in enumerate(DAYS)}
        b = [400.0]
        for i in range(1, len(DAYS)):
            prev_fx = np.log(usd_by_day[DAYS[i - 1]] / usd_by_day[DAYS[i - 2]]) if i >= 2 else 0.0
            b.append(b[-1] * float(np.exp(-2.0 * prev_fx + rng.normal(0, 0.002))))
        for tok, series in ((256265, nifty), (6001, a), (6002, np.array(b))):
            cdl.upsert(db, tok, "day", [cdl.Candle(datetime.combine(d, datetime.min.time(), IST).astimezone(UTC),
                                                   float(c), float(c) * 1.01, float(c) * 0.99, float(c), 2_000_000)
                                        for d, c in zip(DAYS, series, strict=True)], source="kite_hist")
        for i, d in enumerate(DAYS):  # FRED DEXINUS published the next day 14:00 UTC
            db.add(MacroObservation(series_id="DEXINUS", obs_date=d, vintage_start=d, value=float(usd[i]),
                                    published_at=datetime.combine(d + timedelta(days=1), datetime.min.time(), UTC)
                                    + timedelta(hours=14)))
        db.add(IndexConstituent(index_name="NIFTY 500", tradingsymbol="RSKA", instrument_token=6001, industry="IT",
                                valid_from=DAYS[0], source="https://example.test", published_at=DAYS[0]))
        db.commit()


def test_config_seed_versioning_and_append_only(db: Session) -> None:
    v, cfg = rcfg.active(db)
    db.commit()
    assert v == 1 and cfg == rcfg.DEFAULT
    with pytest.raises(ValueError):
        rcfg.save_new_version(db, cfg, "t", "no actual change", "PAPER")
    v2 = rcfg.save_new_version(db, cfg.model_copy(update={"max_open_positions": 6}), "t", "tighter limits", "PAPER")
    db.commit()
    assert v2 == 2 and rcfg.active(db)[1].max_open_positions == 6
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("UPDATE risk_configs SET reason='edited'"))
    db.rollback()


@pytest.fixture
def client(engine: Engine, seeded: None) -> Iterator[TestClient]:
    from app.main import create_app

    maker = sessionmaker(bind=engine)

    def _session() -> Iterator[Session]:
        s = maker()
        try:
            yield s
            s.commit()
        finally:
            s.close()

    with maker() as s:
        user = s.scalars(select(User).where(User.username == "riskuser")).one()
    app = create_app()
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[current_user] = lambda: user
    yield TestClient(app, headers={"x-nexus-request": "1"})


def test_config_change_requires_totp_and_validates(client: TestClient) -> None:
    set_clock(SystemClock())
    cur = client.get("/api/risk/config").json()
    new = {**cur["config"], "risk_per_trade_pct": 0.4}
    body = {"config": new, "reason": "lower risk while paper testing", "confirm": "I UNDERSTAND"}
    assert client.post("/api/risk/config", json={**body, "totp": "000000"}).status_code == 401
    bad = {**body, "config": {**new, "risk_per_trade_pct": 5}, "totp": pyotp.TOTP(SECRET).now()}
    assert client.post("/api/risk/config", json=bad).status_code == 422  # outside allowed range (≤ 2%)
    ok = client.post("/api/risk/config", json={**body, "totp": pyotp.TOTP(SECRET).now()})
    assert ok.status_code == 200 and ok.json()["version"] == cur["version"] + 1
    hist = client.get("/api/risk/config/history").json()
    assert hist[0]["reason"] == "lower risk while paper testing"


def test_simulator_decision_is_signed_persisted_and_append_only(client: TestClient, engine: Engine) -> None:
    set_clock(SimulatedClock(datetime.combine(DAYS[-1], datetime.min.time(), IST).astimezone(UTC)
                             + timedelta(hours=12)))
    r = client.post("/api/risk/check", json={"symbol": "RSKA", "stop": 1.0, "target": 1e9,
                                             "overrides": {"atr": 5.0}})
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["request"]["sector"] == "IT" and rec["request"]["median_volume_20"] == 2_000_000
    # No validated strategy was named, so T12 rejects it (paper needs OOS_VALIDATED or later) — and says why.
    assert not rec["approved"] and rec["approved_qty"] == 0 and any(x.startswith("T12") for x in rec["reasons"])
    with pytest.raises(Exception, match="rejection"):
        verify(risk_service.key(), rec, datetime.fromisoformat(rec["created_at"]))
    assert client.post("/api/risk/check", json={"symbol": "NOPE", "stop": 1}).status_code == 404
    assert client.post("/api/risk/check", json={"symbol": "RSKA", "overrides": {"mode": "AUTO"}}).status_code == 422
    with sessionmaker(bind=engine)() as db:
        stored = db.get(RiskDecisionRecord, uuid.UUID(rec["decision_id"]))
        assert stored is not None and stored.signature == rec["signature"] and stored.source == "simulator"
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text("DELETE FROM risk_decisions"))
        db.rollback()
    listed = client.get("/api/risk/decisions").json()
    assert listed[0]["decision_id"] == rec["decision_id"]
    set_clock(SystemClock())


def test_betas_point_in_time(seeded: None, db: Session) -> None:
    set_clock(SimulatedClock(datetime(2026, 1, 1, tzinfo=UTC)))
    as_of = DAYS[-1]
    assert compute_betas(db, [6001, 6002], as_of, window_days=300) == 10
    db.commit()
    rows = {(r.instrument_token, r.factor): r for r in db.scalars(select(FactorSensitivity).where(
        FactorSensitivity.as_of == as_of))}
    a_nifty = rows[(6001, "nifty")]
    assert a_nifty.beta is not None and 1.2 < a_nifty.beta < 1.8 and a_nifty.n > 100
    b_fx = rows[(6002, "usdinr")]
    assert b_fx.beta is not None and b_fx.beta < -1.5  # lag alignment recovered the true −2 sensitivity
    assert rows[(6001, "brent")].beta is None  # no Brent data → unknown, not zero


def test_holdings_analysis_flags_breaches(db: Session) -> None:
    cfg = rcfg.RiskConfig()
    positions = [Holding(instrument_token=6001, qty=100, price=500, sector="IT", betas={"usdinr": 0.1}),
                 Holding(instrument_token=6002, qty=10, price=400, sector=None)]
    out = analyze(db, positions, 100_000, cfg)
    assert out["positions"][0]["symbol"] == "RSKA" and out["positions"][0]["weight_pct"] == 50.0
    assert any("RSKA is 50.0%" in b for b in out["breaches"]) and any("sector IT" in b for b in out["breaches"])
    assert out["factor_exposure"]["usdinr"] == pytest.approx(0.05) and out["factor_exposure"]["brent"] is None
