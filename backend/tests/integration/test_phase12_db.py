# ruff: noqa: E501  (synthetic fixtures read better unwrapped)
"""Phase 12 exit criterion: an end-to-end, auditable research run on a SYNTHETIC market with a FAKE Claude client.

Checks: every step recorded with timing; opportunity scores with coverage; shortlist from hard gates + score; agent
outputs validated (uncited claims dropped); a trade card for a validated-strategy signal citing the signed risk
decision, with Devil's Advocate objections; a report; audit-log entries; run budget enforcement; append-only records.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import current_user
from app.api.reports import get_runner
from app.core.clock import IST, SimulatedClock, set_clock
from app.core.config import get_settings
from app.db.models import (
    AgentOutput,
    AuditLog,
    IndexConstituent,
    Instrument,
    OpportunityScore,
    ResearchReport,
    Signal,
    StrategyState,
    TradePlan,
    User,
)
from app.db.session import get_session
from app.market_data import candles as cdl
from app.portfolio.context import enrich, paper_portfolio_placeholder
from app.research import run as rr
from app.risk import service as risk_service
from app.technical import runner as tech

pytestmark = pytest.mark.integration


def bdays(n: int, start: date = date(2025, 1, 6)) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = bdays(420)
LAST = DAYS[-1]
NOW = datetime.combine(LAST, time(19, 0), IST)
SYMS = {9201: "ALPHA", 9202: "BRAVO", 9203: "CHARLIE", 9204: "DELTA"}


@pytest.fixture(autouse=True)
def _clock() -> None:
    set_clock(SimulatedClock(NOW.astimezone(UTC)))


class FakeApi:
    """Returns schema-shaped JSON; each response includes one valid citation and one bogus one."""

    def __init__(self) -> None:
        self.messages = self
        self.calls = 0

    def create(self, **kw: Any) -> Any:
        self.calls += 1
        props = kw["output_config"]["format"]["schema"]["properties"]
        user = kw["messages"][0]["content"]
        key = "tech.c1" if '"tech.c1"' in user else "as_of"
        if "objections" in props:
            body = {"objections": [{"claim": "R:R is thin after costs", "source_refs": ["plan.rr_after_costs"], "severity": "medium"},
                                   {"claim": "invented", "source_refs": ["plan.imaginary"], "severity": "high"}],
                    "disconfirming_evidence": [{"claim": "C1 is modest", "source_refs": [key]}],
                    "invalidation_conditions": ["daily close below the stop"], "missing_data": ["no fundamentals"],
                    "injection_suspected": False}
        else:
            body = {"findings": [{"claim": "Evidence date stated", "evidence": "as_of", "source_refs": [key], "confidence": 0.7},
                                 {"claim": "uncited", "evidence": "", "source_refs": [], "confidence": 0.9}],
                    "sub_scores": [{"name": "momentum", "value": 60}], "risks": ["synthetic data"],
                    "recommendation": "neutral", "uncertainty": "high", "missing_data": ["fundamentals"],
                    "injection_suspected": False}
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(body))],
                               usage=SimpleNamespace(input_tokens=3000, output_tokens=400, cache_read_input_tokens=0,
                                                     cache_creation_input_tokens=0), _request_id="t")


@pytest.fixture(scope="module")
def maker(engine: Engine) -> sessionmaker[Session]:
    mk = sessionmaker(bind=engine)
    rng = np.random.default_rng(5)
    t0 = datetime(2025, 1, 1, tzinfo=UTC)
    set_clock(SimulatedClock(NOW.astimezone(UTC)))
    with mk() as db:
        db.merge(Instrument(instrument_token=256265, exchange_token=1, tradingsymbol="NIFTY 50", name="NIFTY 50",
                            exchange="NSE", segment="INDICES", instrument_type="EQ", lot_size=1, tick_size=0.05,
                            first_seen_at=t0, last_seen_at=t0))
        for tok, sym in {256265: "NIFTY 50", **SYMS}.items():
            if tok != 256265:
                db.merge(Instrument(instrument_token=tok, exchange_token=tok, tradingsymbol=sym, name=f"{sym} LIMITED",
                                    exchange="NSE", segment="NSE", instrument_type="EQ", lot_size=1, tick_size=0.05,
                                    first_seen_at=t0, last_seen_at=t0))
                db.add(IndexConstituent(index_name="NIFTY 500", tradingsymbol=sym, instrument_token=tok,
                                        company_name=f"Synthetic {sym}", industry="Capital Goods", valid_from=DAYS[0],
                                        source="synthetic", published_at=DAYS[0]))
            c = 500 * np.exp(np.cumsum(0.0012 + rng.normal(0, 0.012, len(DAYS))))
            cdl.upsert(db, tok, "day", [cdl.Candle(datetime.combine(d, time(0), IST).astimezone(UTC), float(x) * 0.998,
                                                   float(x) * 1.01, float(x) * 0.99, float(x), 6_000_000)
                                        for d, x in zip(DAYS, c, strict=True)], source="kite_hist")
        db.commit()
        assert tech.run(db, list(SYMS), LAST) == 4
        db.commit()
        # two validated-strategy signals through the Risk Engine (PAPER): one approved (OOS_VALIDATED strategy,
        # tick-aligned prices), one rejected (DRAFT strategy) — red team runs only for the approved one
        db.add(StrategyState(strategy_id="volume_breakout", version="1.0.0", state="OOS_VALIDATED", changed_at=NOW,
                             changed_by="test", evidence={"synthetic": True}))
        db.commit()

        def tick(x: float) -> float:
            return round(round(x / 0.05) * 0.05, 2)

        for tok, sym, sid in [(9201, "ALPHA", "volume_breakout"), (9202, "BRAVO", "trend_pullback")]:
            close = float(db.execute(text(f"SELECT close FROM candles_1d WHERE instrument_token = {tok} ORDER BY ts DESC LIMIT 1")).scalar())  # noqa: S608
            limit, stop, target = tick(close * 1.01), tick(close * 0.96), tick(close * 1.13)
            req = enrich(db, sym, "BUY_TO_OPEN_LONG", limit, stop, target, "PAPER", sid,
                         market_open=False, pre_open_allowed=True, entry_zone=(stop, limit))
            record = risk_service.decide(db, req, paper_portfolio_placeholder(), "test")
            db.add(Signal(signal_id=uuid.uuid4(), created_at=NOW, signal_date=LAST, instrument_token=tok, symbol=sym,
                          action="BUY_TO_OPEN_LONG", strategy_id=sid, strategy_version="1.0.0",
                          plan={"signal_close": close, "limit": limit, "stop": stop, "target": target,
                                "reason": sid, "valid_for": LAST.isoformat()},
                          status="risk_approved" if record["approved"] else "risk_rejected",
                          decision_id=uuid.UUID(record["decision_id"]), mode="PAPER"))
        db.commit()
    return mk


def test_end_to_end_research_run(maker: sessionmaker[Session]) -> None:
    api = FakeApi()
    with maker() as db:
        run = rr.Run(db, "manual", "tester", api=api).execute()
        assert run.status == "completed", run.steps
        names = [s["name"] for s in run.steps]
        assert names == ["data_check", "event_impacts", "opportunity_scores", "shortlist", "research_analyst",
                         "trade_plans", "market_narrative", "report"]
        api_calls = api.calls
        assert all(s["status"] == "ok" and s["ms"] >= 0 for s in run.steps)
        assert run.data_as_of["technical_snapshot"] == LAST.isoformat()
        assert run.versions["score"] == "score-1.0" and float(run.spent_inr) > 0
        # scores: C1/C2/C8 available, C5/C7 not (no fundamentals) → coverage < 1 and reasons recorded
        sc = db.scalars(select(OpportunityScore).where(OpportunityScore.date == LAST)).all()
        assert len(sc) == 4
        one = sc[0]
        assert one.coverage < 1.0 and one.components["C5"]["value"] is None and one.components["C5"]["reason"]
        assert one.components["C8"]["value"] is not None
        # agent outputs: every one validated, the uncited claim dropped
        outs = db.scalars(select(AgentOutput).where(AgentOutput.run_id == run.id)).all()
        assert {o.agent for o in outs} == {"research_analyst", "devils_advocate", "market_narrative"}
        assert all(o.status == "ok" and len(o.dropped_claims) >= 1 for o in outs)
        ra = next(o for o in outs if o.agent == "research_analyst")
        assert [f["claim"] for f in ra.output["findings"]] == ["Evidence date stated"]
        # trade cards: approved ALPHA gets a red team; rejected BRAVO (DRAFT strategy) does not
        cards = {p.symbol: p for p in db.scalars(select(TradePlan).where(TradePlan.run_id == run.id))}
        assert set(cards) == {"ALPHA", "BRAVO"}
        bravo = cards["BRAVO"].plan
        assert bravo["risk_decision"]["approved"] is False and "T12" in bravo["risk_decision"]["failed_rules"]
        assert bravo["devils_advocate"]["status"] == "not run" and cards["BRAVO"].red_team_output_id is None
        plan = cards["ALPHA"].plan
        assert plan["symbol"] == "ALPHA" and plan["risk_decision"]["approved"] is True, plan["risk_decision"]
        assert plan["quantity"] > 0
        assert plan["quantity"] == plan["risk_decision"]["approved_qty"]
        assert plan["rr_after_costs"] is not None and plan["targets"]["T2"] is None
        assert [o["claim"] for o in plan["devils_advocate"]["objections"]] == ["R:R is thin after costs"]
        assert plan["invalidation_conditions"] == ["daily close below the stop"]
        # report
        rep = db.scalars(select(ResearchReport).where(ResearchReport.run_id == run.id)).one()
        ids = [s["id"] for s in rep.sections]
        assert ids[:3] == ["summary", "market", "narrative"] and "shortlist" in ids and "audit" in ids
        sl = next(s for s in rep.sections if s["id"] == "shortlist")["data"]["rows"]
        assert sl and all(r["research"]["status"] == "ok" for r in sl)
        assert sorted((r["score"] for r in sl), reverse=True) == [r["score"] for r in sl]
        # audit trail
        acts = [a.action for a in db.scalars(select(AuditLog).where(AuditLog.entity_id == str(run.id)))]
        assert "research_run_started" in acts and "research_run_finished" in acts
        # identical evidence → cached, no new Claude calls; pre-market skips stock research
        run2 = rr.Run(db, "pre_market", "tester", api=api).execute()
        step = next(s for s in run2.steps if s["name"] == "research_analyst")
        assert step["status"] == "skipped"
        nar = db.scalars(select(AgentOutput).where(AgentOutput.run_id == run2.id)).all()
        assert nar and all((o.reason or "").startswith("cached") for o in nar) and api.calls == api_calls


def test_run_budget_and_no_key(maker: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "research_run_budget_inr", 0.0001)
    with maker() as db:
        # a different as-of date makes the evidence new, so the cache cannot answer and the budget must
        run = rr.Run(db, "manual", "tester", as_of=LAST - timedelta(days=1), api=FakeApi()).execute()
        outs = db.scalars(select(AgentOutput).where(AgentOutput.run_id == run.id)).all()
        assert outs and all(o.status == "unavailable" and "research-run budget" in (o.reason or "") for o in outs), [(o.agent, o.status, o.reason) for o in outs]
        assert run.status == "completed"  # AI degrades; the run still completes and says so
        rep = db.scalars(select(ResearchReport).where(ResearchReport.run_id == run.id)).one()
        missing = next(s for s in rep.sections if s["id"] == "missing")["data"]
        assert any("AI analyses unavailable" in m for m in missing)
    monkeypatch.undo()
    with maker() as db:  # no key and no fake client: AI parts unavailable, deterministic parts complete
        run = rr.Run(db, "post_market", "tester", as_of=LAST - timedelta(days=2)).execute()
        assert run.status == "completed"
        outs = db.scalars(select(AgentOutput).where(AgentOutput.run_id == run.id)).all()
        assert all(o.status == "unavailable" and "no Anthropic API key" in (o.reason or "") for o in outs)
        assert any(s["id"] == "paper" for s in db.scalars(select(ResearchReport).where(
            ResearchReport.run_id == run.id)).one().sections)


def test_records_append_only(maker: sessionmaker[Session]) -> None:
    for table in ("research_reports", "agent_outputs", "trade_plans"):
        with maker() as db, pytest.raises(DBAPIError):
            db.execute(text(f"UPDATE {table} SET created_at = now()"))  # noqa: S608 (constant table names)


def test_api(maker: sessionmaker[Session]) -> None:
    def _session() -> Iterator[Session]:
        s = maker()
        try:
            yield s
            s.commit()
        finally:
            s.close()

    from app.main import create_app

    app = create_app()
    ran: list[tuple[str, str]] = []
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_runner] = lambda: lambda kind, user: ran.append((kind, user))
    app.dependency_overrides[current_user] = lambda: User(id=1, username="t", password_hash="x", totp_secret_enc="x")
    c = TestClient(app, headers={"x-nexus-request": "1"})
    s = c.get("/api/scores/latest").json()
    assert s["date"] == LAST.isoformat() and len(s["rows"]) == 4 and s["weights"]["C1"] == 20
    assert c.get("/api/scores/ALPHA").json()["score"]["components"]["C1"]["value"] is not None
    runs = c.get("/api/research-runs").json()
    assert len(runs) >= 3 and runs[-1]["steps"][0]["name"] == "data_check"
    detail = c.get(f"/api/research-runs/{runs[-1]['id']}").json()
    assert detail["agent_outputs"] and detail["versions"]["score"] == "score-1.0"
    reps = c.get("/api/reports").json()
    rep = c.get(f"/api/reports/{reps[0]['id']}").json()
    assert rep["sections"][0]["id"] == "summary"
    assert c.get("/api/plans?symbol=ALPHA").json()[0]["plan"]["symbol"] == "ALPHA"
    assert c.get("/api/agents/outputs?symbol=ALPHA&agent=research_analyst").json()
    fin = c.get("/api/finder").json()
    assert all("score" in r for r in fin["passed"] + fin["rejected"]) and "opportunity score" in fin["score_note"]
    assert c.post("/api/research-runs", json={"kind": "weekly"}).status_code == 202 and ran == [("weekly", "t")]
    assert c.post("/api/research-runs", json={"kind": "nope"}).status_code == 422
    assert c.get("/api/research-runs/999999").status_code == 404
