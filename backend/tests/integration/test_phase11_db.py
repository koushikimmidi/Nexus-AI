# ruff: noqa: E501  (synthetic fixtures read better unwrapped)
"""Phase 11 integration on a SYNTHETIC market with a planted effect: oil marketing companies fall 2.5% the session
after a Brent shock. The event study must VALIDATE the crude rule, betas must pick it up, the impact engine must flag
the OMCs with an expected range, C4 and alerts must react, and the §8.5 queries must answer with evidence."""

from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.agents import extractor
from app.api.deps import current_user
from app.api.graph import get_jobs
from app.core.clock import IST, SimulatedClock, set_clock
from app.db.models import (
    Alert,
    EventImpact,
    IndexConstituent,
    Instrument,
    KgClaim,
    MacroObservation,
    MacroSeries,
    MarketEvent,
    TransmissionRule,
    User,
    WatchlistItem,
)
from app.db.session import get_session
from app.events import factors as fx
from app.events import impact
from app.events import studies as es
from app.graph import build, queries, store
from app.market_data import candles as cdl

pytestmark = pytest.mark.integration


def bdays(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = bdays(date(2023, 1, 2), date(2026, 11, 20))  # ends on a Friday
LAST = DAYS[-1]
SHOCKS = [DAYS[i] for i in range(300, len(DAYS) - 20, 15)] + [DAYS[-3]]  # last shock on Wednesday 18 Nov 2026
OMCS = {9101: "BPCL", 9102: "HINDPETRO", 9103: "IOC"}
NOW = datetime.combine(LAST, time(20, 0), IST)


@pytest.fixture(autouse=True)
def _clock() -> None:
    set_clock(SimulatedClock(NOW.astimezone(UTC)))


def make_pdf(text: str) -> bytes:
    stream = f"BT /F1 10 Tf 40 720 Td ({text}) Tj ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()


@pytest.fixture(scope="module")
def maker(engine: Engine) -> sessionmaker[Session]:
    mk = sessionmaker(bind=engine)
    rng = np.random.default_rng(42)
    t0 = datetime(2023, 1, 1, tzinfo=UTC)
    n = len(DAYS)
    nifty_r = rng.normal(0.0003, 0.01, n)
    brent_r = rng.normal(0.0, 0.01, n)
    shock_idx = {DAYS.index(d) for d in SHOCKS}
    for i in shock_idx:
        brent_r[i] = 0.06
    with mk() as db:
        db.merge(Instrument(instrument_token=256265, exchange_token=1, tradingsymbol="NIFTY 50", name="NIFTY 50",
                            exchange="NSE", segment="INDICES", instrument_type="EQ", lot_size=1, tick_size=0.05,
                            first_seen_at=t0, last_seen_at=t0))
        companies = {**OMCS, 9104: "INFY"}
        for tok, sym in companies.items():
            db.merge(Instrument(instrument_token=tok, exchange_token=tok, tradingsymbol=sym, name=f"{sym} LIMITED",
                                exchange="NSE", segment="NSE", instrument_type="EQ", lot_size=1, tick_size=0.05,
                                first_seen_at=t0, last_seen_at=t0))
            db.add(IndexConstituent(index_name="NIFTY 500", tradingsymbol=sym, instrument_token=tok,
                                    company_name=f"Synthetic {sym} Ltd",
                                    industry="Information Technology" if sym == "INFY" else "Oil Gas & Consumable Fuels",
                                    valid_from=DAYS[0], source="synthetic-index-file", published_at=DAYS[0]))

        def put(tok: int, rets: np.ndarray) -> None:
            closes = 100 * np.exp(np.cumsum(rets))
            cdl.upsert(db, tok, "day", [cdl.Candle(datetime.combine(d, time(0), IST).astimezone(UTC), float(c), float(c),
                                                   float(c), float(c), 1_000_000) for d, c in zip(DAYS, closes,
                                                                                                strict=True)],
                       source="kite_hist")

        put(256265, nifty_r)
        for tok in companies:
            r = nifty_r + rng.normal(0, 0.006, n)
            if tok in OMCS:
                for i in shock_idx:
                    if i + 1 < n:
                        r[i + 1] -= 0.025  # planted: next session after a Brent shock
            put(tok, r)
        db.merge(MacroSeries(series_id="DCOILBRENTEU", source="fred", title="Brent (synthetic)", units="USD",
                             frequency="D", pit_method="obs_lag", lag_days=1, category="commodity"))
        level = 80 * np.exp(np.cumsum(brent_r))
        for d, v in zip(DAYS, level, strict=True):
            db.add(MacroObservation(series_id="DCOILBRENTEU", obs_date=d, vintage_start=d, value=float(v),
                                    published_at=datetime.combine(d + timedelta(days=1), time(7, 0), IST)))
        db.commit()
    return mk


def test_graph_sensitivities_and_studies(maker: sessionmaker[Session]) -> None:
    with maker() as db:
        g = build.sync_structure(db)
        assert g["companies"] == 4 and g["industry_links"] == 4
        assert fx.compute(db, [9101, 9102, 9103, 9104], LAST) > 0
        db.commit()
        b = fx.latest(db, "brent", [9101])[9101]
        assert b.beta is not None and b.beta < 0 and abs(b.beta / (b.se or 1)) >= 2
        out = es.run(db, LAST)
        db.commit()
        assert out["rules"]["crude_up_input_cost"] == "VALIDATED"
        assert out["rules"]["inr_depreciation_exporters"] == "UNVALIDATED"  # no USD/INR data stored
        rule = db.get(TransmissionRule, ("crude_up_input_cost", "1"))
        assert rule is not None and rule.status == "VALIDATED"
        grp = es.latest_group_results(db)["crude_up_input_cost:0"]
        assert grp.n >= 20 and grp.mean is not None and grp.mean < -0.015 and (grp.p_adj or 1) <= 0.10


def test_impacts_c4_alerts(maker: sessionmaker[Session]) -> None:
    with maker() as db:
        db.add(WatchlistItem(instrument_token=9101, symbol="BPCL", note=None, added_at=NOW, added_by="t"))
        db.commit()
        out = impact.run(db, LAST)
        db.commit()
        assert out["events"] >= 1
        ev = db.scalar(select(MarketEvent).where(MarketEvent.source_ref == f"brent:{SHOCKS[-1].isoformat()}"))
        assert ev is not None and ev.verification == "CONFIRMED" and ev.kind == "factor_shock"
        imps = {i.symbol: i for i in db.scalars(select(EventImpact).where(
            EventImpact.event_id == ev.id, EventImpact.rule_id == "crude_up_input_cost"))}
        assert set(imps) == set(OMCS.values())
        b = imps["BPCL"]
        assert b.expected_direction == "negative" and b.confidence == "high" and b.rule_status == "VALIDATED"
        assert b.move_lo is not None and b.move_hi is not None and b.move_lo < b.move_hi < 0.01
        assert b.evidence["empirical_beta"] < 0 and b.evidence["event_study_n"] >= 20
        assert b.abnormal_return is not None and b.abnormal_return < 0  # the planted reaction happened on 19 Nov
        assert b.priced_in_status in ("PARTIALLY_REFLECTED", "FULLY_REFLECTED", "OVERREACTION")
        score, parts = impact.c4(db, 9101, NOW)
        assert score < 50 and parts
        alerts = db.scalars(select(Alert).where(Alert.kind == "event_impact")).all()
        # alert only when not yet (fully) reflected; either way the rule is evaluated and recorded
        assert all("BPCL" in a.text for a in alerts)


def test_claims_and_queries(maker: sessionmaker[Session]) -> None:
    with maker() as db:
        csv_body = (b"from_symbol,rel_type,to_type,to_key,to_name,weight,unit,source_url,page,quote,confidence\n"
                    b"INFY,REVENUE_EXPOSURE,country,usa,United States,60,pct_revenue,https://example.test/ar.pdf,12,"
                    b"North America 60% of revenue,0.9\n"
                    b"BPCL,OWNS,facility,mumbai_refinery,Mumbai Refinery,,flag,https://example.test/bpcl.pdf,4,"
                    b"Our Mumbai Refinery,0.9\n"
                    b"NOPE,OWNS,facility,x,x,,flag,https://example.test,1,q,0.5\n")
        res = store.import_claims_csv(db, csv_body, "t", "PAPER")
        assert res["imported"] == 2 and len(res["errors"]) == 1
        ex = queries.exposed(db, "REVENUE_EXPOSURE", "country", "usa")
        assert ex["verified"] == [] and ex["pending_review"][0]["symbol"] == "INFY"
        claim = db.scalar(select(KgClaim).where(KgClaim.source_ref == "https://example.test/ar.pdf"))
        assert claim is not None
        store.review_claim(db, claim.id, "verified", "t", "PAPER")
        ex = queries.exposed(db, "REVENUE_EXPOSURE", "country", "usa", industry="Information")
        assert ex["verified"][0]["symbol"] == "INFY" and ex["verified"][0]["weight"] == 60
        own = queries.owner(db, "Mumbai")
        assert own["results"][0]["owner"] == "BPCL" and own["results"][0]["verified"] is False
        fs = queries.factor_shock(db, "brent", 6)
        assert {r["symbol"] for r in fs["most_negative"]} >= set(OMCS.values())
        sh = queries.shared_exposure(db, ["BPCL", "HINDPETRO", "INFY"])
        brent_neg = [gr for gr in sh["empirical"] if gr["factor"] == "brent" and gr["sign"] == "negative"]
        assert brent_neg and {m["symbol"] for m in brent_neg[0]["members"]} >= {"BPCL", "HINDPETRO"}
        db.commit()


class FakeApi:
    def __init__(self) -> None:
        self.messages = self

    def create(self, **kw: Any) -> Any:
        body = {"injection_suspected": False, "claims": [
            {"rel_type": "REVENUE_EXPOSURE", "to_type": "country", "to_name": "United States", "weight": 41,
             "unit": "pct_revenue", "page": 1, "quote": "Exports to United States contributed 41% of revenue",
             "confidence": 0.9},
            {"rel_type": "OWNS", "to_type": "facility", "to_name": "Imaginary Plant", "weight": -1, "unit": "flag",
             "page": 1, "quote": "We own the Imaginary Plant in Gujarat", "confidence": 0.8}]}
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(body))],
                               usage=SimpleNamespace(input_tokens=900, output_tokens=200, cache_read_input_tokens=0,
                                                     cache_creation_input_tokens=0), _request_id="t")


def test_extractor_with_fake_client(maker: sessionmaker[Session]) -> None:
    pdf = make_pdf("Segment note: Exports to United States contributed 41% of revenue in FY2025.")
    assert "41%" in extractor.pdf_pages(pdf)[0]
    with maker() as db:
        out = extractor.extract(db, "INFY", "infy_ar.pdf", pdf, "t", api=FakeApi())
        assert out["claims_kept"] == 1 and out["claims_dropped"] == 1
        assert out["drop_reasons"] == {"quote not found on the cited page": 1}
        assert extractor.extract(db, "INFY", "infy_ar.pdf", pdf, "t", api=FakeApi())["duplicate"] is True
        db.commit()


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
    ran: list[str] = []
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_jobs] = lambda: {"refresh": lambda: ran.append("r"), "studies": lambda: ran.append("s")}
    app.dependency_overrides[current_user] = lambda: User(id=1, username="t", password_hash="x", totp_secret_enc="x")
    c = TestClient(app, headers={"x-nexus-request": "1"})
    assert c.get("/api/graph/summary").json()["entities"]["company"] == 4
    hit = c.get("/api/graph/search?q=BPCL").json()
    ent = c.get(f"/api/graph/entities/{hit[0]['id']}").json()
    assert any(r["type"] == "BELONGS_TO" and r["verified"] for r in ent["relationships"])
    assert any(s["factor"] == "brent" for s in ent["sensitivities"])
    rules = {r["rule_id"]: r for r in c.get("/api/events/rules").json()}
    assert rules["crude_up_input_cost"]["status"] == "VALIDATED" and rules["crude_up_input_cost"]["studies"]
    a = c.get("/api/events/assessments?days=30").json()["events"]
    brent = next(e for e in a if e["kind"] == "factor_shock" and e["payload"]["factor"] == "brent")
    assert brent["affected"][0]["confidence"] == "high"
    assert c.get("/api/events/c4/BPCL").json()["c4"] < 50
    assert c.get("/api/graph/query/factor-shock?factor=brent&move_pct=6").json()["most_negative"]
    assert c.get("/api/graph/query/factor-shock?factor=nope").status_code == 422
    pend = c.get("/api/graph/claims/pending").json()
    assert pend and c.post(f"/api/graph/claims/{pend[0]['claim_id']}/review",
                           json={"decision": "rejected"}).json()["status"] == "rejected"
    assert c.post("/api/graph/claims/999999/review", json={"decision": "verified"}).status_code == 404
    pdf = base64.b64encode(make_pdf("Exports to United States contributed 41% of revenue")).decode()
    r = c.post("/api/graph/extract", json={"symbol": "INFY", "file_name": "x.pdf", "content_b64": pdf})
    assert r.status_code == 503  # no Anthropic key in tests
    assert c.post("/api/events/refresh").status_code == 202 and c.post("/api/graph/sync").status_code == 202
    assert ran == ["r", "s"]
    assert c.get("/api/events/stats").json()["rules_by_status"]["VALIDATED"] >= 1
