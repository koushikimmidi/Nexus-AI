"""Phase 9 integration: imports (versioning, restatement, duplicates, PIT), append-only, surveillance snapshots,
results calendar, fundamental snapshots, earnings reactions, API endpoints and Risk Engine wiring.

All company data is SYNTHETIC.
"""

from __future__ import annotations

import base64
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import current_user
from app.api.fundamentals import get_recompute
from app.core.clock import IST, SimulatedClock, set_clock
from app.db.models import FinancialStatement, FundamentalSnapshot, IndexConstituent, Instrument, User
from app.db.session import get_session
from app.fundamentals import imports, service
from app.market_data import candles as cdl

pytestmark = pytest.mark.integration

TOK, SYM = 5501, "FUNDA"
NOW = datetime(2026, 11, 20, 18, 0, tzinfo=IST)


def at(y: int, m: int, d: int, h: int = 18) -> datetime:
    return datetime(y, m, d, h, 0, tzinfo=IST)


def bdays(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = bdays(date(2024, 1, 1), date(2026, 11, 20))

FY_ROWS = """symbol,period_end,period_type,consolidated,line_item,value,unit
{s},{e},FY,true,revenue,{rev},INR_CR
{s},{e},FY,true,cost_materials,{cm},INR_CR
{s},{e},FY,true,employee_cost,150,INR_CR
{s},{e},FY,true,other_expenses,100,INR_CR
{s},{e},FY,true,depreciation,50,INR_CR
{s},{e},FY,true,finance_costs,20,INR_CR
{s},{e},FY,true,pbt,{pbt},INR_CR
{s},{e},FY,true,pat,{pat},INR_CR
{s},{e},FY,true,cfo,{cfo},INR_CR
{s},{e},FY,true,paid_up_capital,100,INR_CR
{s},{e},FY,true,face_value,10,INR
{s},{e},I,true,total_assets,{ta},INR_CR
{s},{e},I,true,current_assets,{ca},INR_CR
{s},{e},I,true,current_liabilities,400,INR_CR
{s},{e},I,true,total_equity,{eq},INR_CR
{s},{e},I,true,total_liabilities,{tl},INR_CR
{s},{e},I,true,other_equity,{oe},INR_CR
{s},{e},I,true,borrowings_noncurrent,{bn},INR_CR
{s},{e},I,true,trade_receivables,150,INR_CR
{s},{e},I,true,ppe,700,INR_CR
"""


def fy_csv(e: str, rev: float, pat: float, ta: float, eq: float, bn: float, ca: float = 900, cfo: float = 260) -> bytes:
    return FY_ROWS.format(s=SYM, e=e, rev=rev, cm=rev * 0.4, pbt=pat / 0.75, pat=pat, cfo=cfo, ta=ta, ca=ca,
                          eq=eq, tl=ta - eq, oe=eq - 100, bn=bn).encode()


@pytest.fixture(scope="module")
def maker(engine: Engine) -> sessionmaker[Session]:
    mk = sessionmaker(bind=engine)
    t0 = datetime(2024, 1, 1, tzinfo=UTC)
    with mk() as db:
        for tok, sym, seg in [(TOK, SYM, "NSE"), (5502, "LISTED", "NSE"), (256265, "NIFTY 50", "INDICES")]:
            db.merge(Instrument(instrument_token=tok, exchange_token=tok, tradingsymbol=sym, name=sym, exchange="NSE",
                                segment=seg, instrument_type="EQ", lot_size=1, tick_size=0.05, first_seen_at=t0,
                                last_seen_at=t0))
        db.add(IndexConstituent(index_name="NIFTY 500", tradingsymbol=SYM, instrument_token=TOK,
                                industry="Capital Goods", valid_from=DAYS[0], source="synthetic", published_at=DAYS[0]))
        for tok, base, step in [(TOK, 400.0, 0.2), (256265, 20000.0, 2.0)]:
            cdl.upsert(db, tok, "day", [cdl.Candle(datetime.combine(d, datetime.min.time(), IST).astimezone(UTC),
                                                   base + step * i, base + step * i + 1, base + step * i - 1,
                                                   base + step * i, 1_000_000) for i, d in enumerate(DAYS)],
                       source="kite_hist")
        db.commit()
    return mk


@pytest.fixture(autouse=True)
def _clock() -> None:
    set_clock(SimulatedClock(NOW.astimezone(UTC)))  # the global conftest resets to the system clock after each test


def test_import_versions_restatement_and_pit(maker: sessionmaker[Session]) -> None:
    with maker() as db:
        r1 = imports.import_file(db, "statements_csv", "fy24.csv", fy_csv("2024-03-31", 900, 165, 1900, 1000, 260,
                                                                            ca=800, cfo=180),
                                 actor="t", mode="PAPER", published_at=at(2024, 5, 10))
        r2 = imports.import_file(db, "statements_csv", "fy25.csv", fy_csv("2025-03-31", 1000, 210, 2000, 1200, 200),
                                 actor="t", mode="PAPER", published_at=at(2025, 5, 9))
        db.commit()
        assert r1["inserted"] == 20 and r2["inserted"] == 20 and r1["tokens"] == [TOK]
        dup = imports.import_file(db, "statements_csv", "again.csv", fy_csv("2025-03-31", 1000, 210, 2000, 1200, 200),
                                  actor="t", mode="PAPER", published_at=at(2025, 5, 9))
        assert dup["duplicate"] is True
        # restatement of FY25 PAT published later → version 2; earlier reads still see version 1
        rs = b"symbol,period_end,period_type,consolidated,line_item,value,unit\n" \
             b"FUNDA,2025-03-31,FY,true,pat,200,INR_CR\nFUNDA,2025-03-31,FY,true,revenue,1000,INR_CR\n"
        r3 = imports.import_file(db, "statements_csv", "restate.csv", rs, actor="t", mode="PAPER",
                                 published_at=at(2025, 8, 1))
        db.commit()
        assert r3["restated"] == 1 and r3["unchanged"] == 1
        before, _ = service.book_as_of(db, TOK, at(2025, 7, 1))
        after, basis = service.book_as_of(db, TOK, at(2025, 8, 2))
        assert before.flows[("FY", date(2025, 3, 31))]["pat"] == 210e7
        assert after.flows[("FY", date(2025, 3, 31))]["pat"] == 200e7 and basis == "consolidated"
        none_yet, _ = service.book_as_of(db, TOK, at(2024, 5, 9))
        assert none_yet.flows == {}  # nothing public before the first filing
        # back-dated import behind a held version is refused
        with pytest.raises(imports.ImportRejected, match="publication order"):
            imports.import_file(db, "statements_csv", "old.csv", rs.replace(b"200", b"205"), actor="t",
                                mode="PAPER", published_at=at(2025, 7, 1))
        db.rollback()
        with pytest.raises(imports.ImportRejected, match="future"):
            imports.import_file(db, "fii_dii", "f.csv", b"date,category,buy,sell\n2026-11-20,FII,1,2\n",
                                actor="t", mode="PAPER", published_at=NOW + timedelta(days=1))


def test_statements_append_only(maker: sessionmaker[Session]) -> None:
    with maker() as db, pytest.raises(DBAPIError):
        db.execute(text("UPDATE financial_statements SET value = 1"))
    with maker() as db, pytest.raises(DBAPIError):
        db.execute(text("DELETE FROM imported_files"))


def test_surveillance_snapshots_and_calendar(maker: sessionmaker[Session]) -> None:
    with maker() as db:
        imports.import_file(db, "surveillance", "asm1.csv", b"Symbol,Stage\nFUNDA,Stage I\nLISTED,\n", actor="t",
                            mode="PAPER", published_at=at(2026, 11, 2), list_name="ASM")
        db.commit()
        assert service.surveillance_flags(db, TOK, date(2026, 11, 3)) == ["ASM:Stage I"]
        assert service.surveillance_flags(db, TOK, date(2026, 11, 1)) == []  # before it was published
        imports.import_file(db, "surveillance", "asm2.csv", b"Symbol,Stage\nLISTED,\n", actor="t", mode="PAPER",
                            published_at=at(2026, 11, 10), list_name="ASM")
        db.commit()
        assert service.surveillance_flags(db, TOK, date(2026, 11, 12)) == []  # removed from the list
        assert service.surveillance_flags(db, TOK, date(2026, 11, 5)) == ["ASM:Stage I"]  # history kept
        with pytest.raises(imports.ImportRejected):
            imports.import_file(db, "surveillance", "x.csv", b"Symbol\nA\n", actor="t", mode="PAPER",
                                list_name="NOPE")
        ev = b"SYMBOL,COMPANY NAME,PURPOSE,BOARD MEETING DATE\nFUNDA,F,Financial Results,25-Nov-2026\n" \
             b"FUNDA,F,Dividend,10-Dec-2026\n"
        r = imports.import_file(db, "corporate_events", "bm.csv", ev, actor="t", mode="PAPER",
                                published_at=at(2026, 11, 15))
        db.commit()
        assert r["by_type"] == {"RESULTS": 1, "DIVIDEND": 1}
        nxt = service.next_results(db, TOK, date(2026, 11, 20))
        assert nxt is not None and nxt["date"] == date(2026, 11, 25)
        assert nxt["trading_days"] == 3 and nxt["exact"] is False  # 23, 24, 25 Nov (no verified calendar loaded)
        assert service.next_results(db, TOK, date(2026, 11, 20), at=at(2026, 11, 14)) is None


def test_snapshot_and_risk_wiring(maker: sessionmaker[Session]) -> None:
    with maker() as db:
        q = b"symbol,period_end,period_type,consolidated,line_item,value,unit\n"
        for e, pub, pat in [("2025-06-30", at(2025, 7, 20, 16), 50), ("2025-09-30", at(2025, 10, 20, 12), 55),
                            ("2025-12-31", at(2026, 1, 20, 16), 60), ("2026-03-31", at(2026, 4, 25, 16), 65)]:
            body = q + f"FUNDA,{e},Q,true,pat,{pat},INR_CR\nFUNDA,{e},Q,true,revenue,{pat * 5},INR_CR\n".encode()
            imports.import_file(db, "statements_csv", f"q{e}.csv", body, actor="t", mode="PAPER", published_at=pub)
        db.commit()
        assert service.run(db, [TOK], date(2026, 11, 20)) == 1
        db.commit()
        snap = db.get(FundamentalSnapshot, (TOK, date(2026, 11, 20), "fund-1.0"))
        assert snap is not None and snap.basis == "consolidated"
        assert snap.inputs["ttm_basis"] == "TTM to 2026-03-31"
        px = 400.0 + 0.2 * (len(DAYS) - 1)
        assert snap.ratios["pe"] == round(px * 1e8 / (230e7), 2)  # 10 cr shares × price / TTM PAT 230 cr
        assert snap.forensic["piotroski"] is not None
        hist = service.earnings_history(db, TOK, 256265, date(2026, 11, 20))
        by_q = {r["quarter_end"]: r for r in hist["results"]}
        # published 16:00 (after close) → reaction on the next session; 12:00 → same session
        assert by_q[date(2025, 6, 30)]["reaction_day"] == date(2025, 7, 21)
        assert by_q[date(2025, 9, 30)]["reaction_day"] == date(2025, 10, 20)
        assert "drift_20d" in by_q[date(2025, 6, 30)] and hist["summary"]["reaction"]["n"] == 4
        # Risk Engine inputs now carry the results date and surveillance flags
        from app.portfolio.context import enrich

        req = enrich(db, SYM, "BUY_TO_OPEN_LONG", 600.0, 580.0, 650.0, "PAPER", None)
        assert req.days_to_results == 3 and req.surveillance_flags == []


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
    app.dependency_overrides[get_session] = _session
    ran: list[int] = []
    app.dependency_overrides[get_recompute] = lambda: lambda: ran.append(1)
    app.dependency_overrides[current_user] = lambda: User(id=1, username="t", password_hash="x", totp_secret_enc="x")
    c = TestClient(app, headers={"x-nexus-request": "1"})
    body = (b"Category,Date,Buy Value,Sell Value,Net Value\n"
            b"FII/FPI *,20-Nov-2026,100,150,-50\nDII **,20-Nov-2026,90,40,50\n")
    r = c.post("/api/imports", json={"kind": "fii_dii", "file_name": "fiidii.csv",
                                     "content_b64": base64.b64encode(body).decode()})
    assert r.status_code == 201 and r.json()["inserted"] == 2
    assert c.post("/api/imports", json={"kind": "fii_dii", "file_name": "x", "content_b64": "%%%"}).status_code == 422
    assert c.post("/api/imports", json={"kind": "nope", "file_name": "x",
                                        "content_b64": base64.b64encode(b"a").decode()}).status_code == 422
    f = c.get("/api/flows/institutional").json()
    assert f["net_totals_cr"] == {"FII": -50.0, "DII": 50.0}
    assert ran == [1]  # snapshot recompute scheduled after a successful import
    assert "fii_dii" in {i["kind"] for i in c.get("/api/imports").json()}
    fu = c.get(f"/api/fundamentals/{SYM}").json()
    assert fu["basis"] == "consolidated" and fu["restated_values"] == 1 and fu["years"]
    assert fu["next_results"]["date"] == "2026-11-25"
    cal = c.get("/api/events/calendar?days=30").json()
    assert [e["type"] for e in cal["events"]] == ["RESULTS", "DIVIDEND"]
    assert c.get("/api/fundamentals/NOPE").status_code == 404
    with maker() as db:
        assert db.query(FinancialStatement).filter(FinancialStatement.version > 1).count() == 1
