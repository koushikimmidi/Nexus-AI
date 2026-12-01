# ruff: noqa: E501  (synthetic fixtures read better unwrapped)
"""Phase 13 integration on SYNTHETIC data: a paper strategy whose live results fall well below its backtest is flagged
DEGRADED, a proposal is raised (not applied), and only an approved decision with a valid authenticator code changes
its state. Also: counterfactual outcomes for rejected signals, classifier calibration from labels, score forward IC."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta

import numpy as np
import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import current_user
from app.api.learning import get_learning_runner
from app.backtesting.service import current_state
from app.core.clock import IST, SimulatedClock, set_clock
from app.core.config import get_settings
from app.core.security import encrypt
from app.db.models import (
    Backtest,
    BacktestTrade,
    CalibrationMetric,
    EvalLabel,
    EventClassification,
    ImprovementProposal,
    Instrument,
    JournalEntry,
    NewsCluster,
    OpportunityScore,
    Signal,
    SignalOutcome,
    StrategyState,
    User,
)
from app.db.session import get_session
from app.learning import calibration, drift, outcomes, proposals
from app.market_data import candles as cdl

pytestmark = pytest.mark.integration


def bdays(n: int, start: date = date(2026, 1, 5)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = bdays(120)
LAST = DAYS[-1]
NOW = datetime.combine(LAST, time(20, 0), IST)
TOKS = list(range(9301, 9313))
SECRET = pyotp.random_base32()


@pytest.fixture(autouse=True)
def _clock() -> None:
    set_clock(SimulatedClock(NOW.astimezone(UTC)))


@pytest.fixture(scope="module")
def maker(engine: Engine) -> sessionmaker[Session]:
    mk = sessionmaker(bind=engine)
    rng = np.random.default_rng(13)
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    set_clock(SimulatedClock(NOW.astimezone(UTC)))
    with mk() as db:
        db.merge(Instrument(instrument_token=256265, exchange_token=1, tradingsymbol="NIFTY 50", name="NIFTY 50",
                            exchange="NSE", segment="INDICES", instrument_type="EQ", lot_size=1, tick_size=0.05,
                            first_seen_at=t0, last_seen_at=t0))
        closes_by_tok: dict[int, np.ndarray] = {}
        for tok in [256265, *TOKS]:
            if tok != 256265:
                db.merge(Instrument(instrument_token=tok, exchange_token=tok, tradingsymbol=f"L{tok}", name=f"L{tok}",
                                    exchange="NSE", segment="NSE", instrument_type="EQ", lot_size=1, tick_size=0.05,
                                    first_seen_at=t0, last_seen_at=t0))
            c = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.015, len(DAYS))))
            closes_by_tok[tok] = c
            cdl.upsert(db, tok, "day", [cdl.Candle(datetime.combine(d, time(0), IST).astimezone(UTC), float(x),
                                                   float(x) * 1.01, float(x) * 0.99, float(x), 1_000_000)
                                        for d, x in zip(DAYS, c, strict=True)], source="kite_hist")
        # opportunity scores whose C1 is the rank of the forward 10-session return (a planted predictive component)
        for i, d in enumerate(DAYS[:-11]):
            fwd = {t: closes_by_tok[t][i + 10] / closes_by_tok[t][i] - closes_by_tok[256265][i + 10] / closes_by_tok[256265][i] for t in TOKS}
            order = sorted(TOKS, key=lambda t: fwd[t])
            for rank, t in enumerate(order):
                c1 = 100 * rank / (len(TOKS) - 1)
                noise = float(rng.uniform(0, 100))
                db.add(OpportunityScore(instrument_token=t, date=d, score_version="score-1.0", symbol=f"L{t}",
                                        score=round(0.5 * c1 + 0.5 * noise, 1), classification="Weak", coverage=1.0,
                                        components={"C1": {"value": c1}, "C2": {"value": noise}}, computed_at=NOW))
        # strategy in PAPER_TRADING with a good backtest and poor live (paper) results
        db.add(StrategyState(strategy_id="volume_breakout", version="1.0.0", state="PAPER_TRADING", changed_at=NOW,
                             changed_by="test", evidence={"synthetic": True}))
        bt = uuid.uuid4()
        db.add(Backtest(id=bt, kind="is_oos", strategy_id="volume_breakout", strategy_version="1.0.0", params={},
                        config={}, universe="NIFTY 500", status="done", code_commit="test", seed=0,
                        requested_by="test", created_at=t0, finished_at=t0))
        db.flush()
        for k, r in enumerate(rng.normal(0.5, 1.0, 300)):
            db.add(BacktestTrade(backtest_id=bt, instrument_token=9301, symbol="L9301", entry_date=date(2025, 1, 2),
                                 entry_price=100, exit_date=date(2025, 1, 3) + timedelta(days=k % 300), exit_price=101,
                                 qty=1, initial_stop=95, target=110, exit_reason="target" if r > 0 else "stop",
                                 gross_pnl=0, charges=0, net_pnl=0, r_multiple=float(r), mae_r=0, mfe_r=0, bars_held=3))
        for k, r in enumerate(list(rng.normal(-0.7, 1.0, 30)) + [-1.0] * 5):
            db.add(JournalEntry(account_id=1, instrument_token=9302, symbol="L9302", strategy_id="volume_breakout",
                                opened_at=NOW - timedelta(days=60 - k), closed_at=NOW - timedelta(days=59 - k), qty=1,
                                entry_price=100, exit_price=100 + r, initial_stop=99, exit_reason="stop",
                                gross_pnl=r, charges=0, net_pnl=r, r_multiple=float(r), mae_r=-1, mfe_r=0.5,
                                bars_held=2))
        # a rejected signal 30 sessions ago (counterfactual outcome from bars)
        sd = DAYS[-30]
        c0 = float(closes_by_tok[9303][-30])
        db.add(Signal(signal_id=uuid.uuid4(), created_at=NOW, signal_date=sd, instrument_token=9303, symbol="L9303",
                      action="BUY_TO_OPEN_LONG", strategy_id="volume_breakout", strategy_version="1.0.0",
                      plan={"limit": round(c0 * 1.02, 2), "stop": round(c0 * 0.95, 2), "target": round(c0 * 1.08, 2)},
                      status="risk_rejected", decision_id=None, mode="PAPER"))
        # classifier calibration inputs
        cl = NewsCluster(first_published_at=NOW, last_published_at=NOW, headline="SYNTHETIC", size=1, domains={},
                         top_credibility="primary", verification="CONFIRMED", simhash=1, tokens=["x"], relevant=True,
                         status="classified", updated_at=NOW)
        db.add(cl)
        db.flush()
        db.add(EventClassification(cluster_id=cl.id, content_hash="h", classifier_version="cls-1.0", prompt_version="p",
                                   taxonomy_version="1.0", model="m", event_type="company.results", sentiment="positive",
                                   novelty="new", scope="company", duration="transient", confidence=0.8,
                                   injection_suspected=False, entities=[], dropped=[], credibility_note=None,
                                   llm_call_id=None, created_at=NOW))
        db.add(EvalLabel(cluster_id=cl.id, event_type="company.results", direction="positive", entities=[],
                         note=None, labelled_by="t", labelled_at=NOW))
        db.add(User(id=77, username="learner", password_hash="x",
                    totp_secret_enc=encrypt(get_settings().secret_key.get_secret_value(), SECRET, "totp")))
        db.commit()
    return mk


def test_outcomes_calibration_health_proposal(maker: sessionmaker[Session]) -> None:
    with maker() as db:
        c = outcomes.evaluate(db, LAST)
        db.commit()
        assert c["new"] == 1
        o = db.scalars(select(SignalOutcome)).one()
        assert o.kind == "counterfactual" and o.accepted is False and o.status in ("final", "no_fill")
        assert o.p_hat is not None  # backtest hit rate known before the signal date
        again = outcomes.evaluate(db, LAST)
        assert again["skipped_final"] == 1  # final outcomes are never re-written
        res = calibration.run(db, LAST)
        db.commit()
        assert res["classifier"] == 1 and res["score_forward"] > 300
        cls = db.scalars(select(CalibrationMetric).where(CalibrationMetric.kind == "classifier")).one()
        assert cls.brier == round((1 - 0.8) ** 2, 6) and cls.hit_rate == 1.0
        sf = db.scalars(select(CalibrationMetric).where(CalibrationMetric.kind == "score_forward",
                                                        CalibrationMetric.key == "all")).one()
        ics = sf.details["information_coefficients"]
        assert ics["C1"]["mean"] > 0.9 and abs(ics["C2"]["mean"]) < 0.2  # planted C1, noise C2
        health = {h.strategy_id: h for h in drift.strategy_health(db, LAST)}
        db.commit()
        vb = health["volume_breakout"]
        assert vb.status == "DEGRADED" and vb.n_live == 35 and vb.p_degraded is not None and vb.p_degraded < 0.05
        assert vb.consecutive_losses >= 5
        assert health["ema_9_15_cross"].status == "INSUFFICIENT"
        out = proposals.run(db, LAST)
        db.commit()
        assert out["strategy"] == 1 and out["weights"]["status"] == "evaluated"
        assert proposals.run(db, LAST)["strategy"] == 0  # no duplicate open proposal
        p = db.scalars(select(ImprovementProposal).where(ImprovementProposal.kind == "strategy_state")).one()
        assert p.status == "proposed" and p.proposal["to"] == "DEGRADED"
        assert current_state(db, "volume_breakout", "1.0.0") == "PAPER_TRADING"  # proposed, not applied
        db.commit()


def test_append_only(maker: sessionmaker[Session]) -> None:
    for table in ("calibration_metrics", "strategy_health"):
        with maker() as db, pytest.raises(DBAPIError):
            db.execute(text(f"DELETE FROM {table}"))  # noqa: S608 (constant table names)


def test_api_and_decision(maker: sessionmaker[Session]) -> None:
    def _session() -> Iterator[Session]:
        s = maker()
        try:
            yield s
            s.commit()
        finally:
            s.close()

    from app.main import create_app

    with maker() as db:
        user = db.get(User, 77)
        assert user is not None
        db.expunge(user)
    app = create_app()
    ran: list[int] = []
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_learning_runner] = lambda: lambda: ran.append(1)
    app.dependency_overrides[current_user] = lambda: user
    c = TestClient(app, headers={"x-nexus-request": "1"})
    assert c.get("/api/learning/outcomes?days=365").json()[0]["kind"] == "counterfactual"
    kinds = {r["kind"] for r in c.get("/api/learning/calibration").json()}
    assert {"classifier", "score_forward", "signal_hit", "impact_direction"} <= kinds
    h = c.get("/api/learning/health").json()
    assert any(s["strategy"] == "volume_breakout" and s["status"] == "DEGRADED" for s in h["strategies"])
    assert "components" in h["input_drift"]
    pid = c.get("/api/learning/proposals").json()["proposed"][0]["id"]
    bad = c.post(f"/api/learning/proposals/{pid}/decision", json={"decision": "approved", "totp": "000000"})
    assert bad.status_code == 403
    ok = c.post(f"/api/learning/proposals/{pid}/decision",
                json={"decision": "approved", "totp": pyotp.TOTP(SECRET).at(NOW), "note": "synthetic test"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved", ok.text
    again = c.post(f"/api/learning/proposals/{pid}/decision", json={"decision": "rejected", "totp": pyotp.TOTP(SECRET).at(NOW)})
    assert again.status_code == 409
    with maker() as db:
        assert current_state(db, "volume_breakout", "1.0.0") == "DEGRADED"  # applied only after approval
    assert c.post("/api/learning/run").status_code == 202 and ran == [1]
