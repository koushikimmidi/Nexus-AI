"""Phase 9 unit tests: ratios, forensic scores (against independent hand arithmetic), parsers, C5 scoring.

All company figures here are SYNTHETIC test values chosen to make the arithmetic checkable by hand.
"""

# ruff: noqa: E501  (the synthetic XBRL document is clearer unwrapped)
from __future__ import annotations

import math
from datetime import date

import pytest

from app.core.config import REPO_ROOT
from app.fundamentals import parsers as p
from app.fundamentals import ratios as rt
from app.fundamentals.service import pct_rank, score_c5

E0, E1, E2, E3 = date(2025, 3, 31), date(2024, 3, 31), date(2023, 3, 31), date(2022, 3, 31)

Y0 = {"revenue": 1000.0, "cost_materials": 400.0, "employee_cost": 150.0, "other_expenses": 100.0,
      "depreciation": 50.0, "finance_costs": 20.0, "pbt": 280.0, "tax": 70.0, "pat": 210.0, "cfo": 260.0,
      "capex": 80.0, "paid_up_capital": 100.0, "face_value": 10.0}
B0 = {"total_assets": 2000.0, "current_assets": 900.0, "current_liabilities": 400.0, "total_equity": 1200.0,
      "total_liabilities": 800.0, "other_equity": 1100.0, "borrowings_noncurrent": 200.0, "borrowings_current": 50.0,
      "trade_receivables": 150.0, "inventories": 100.0, "trade_payables": 80.0, "cash": 120.0, "ppe": 700.0}
Y1 = {"revenue": 900.0, "cost_materials": 380.0, "employee_cost": 140.0, "other_expenses": 90.0,
      "depreciation": 45.0, "finance_costs": 25.0, "pbt": 220.0, "tax": 55.0, "pat": 165.0, "cfo": 180.0,
      "capex": 70.0, "paid_up_capital": 100.0, "face_value": 10.0}
B1 = {"total_assets": 1900.0, "current_assets": 800.0, "current_liabilities": 420.0, "total_equity": 1000.0,
      "total_liabilities": 900.0, "other_equity": 900.0, "borrowings_noncurrent": 260.0, "borrowings_current": 40.0,
      "trade_receivables": 140.0, "inventories": 95.0, "trade_payables": 75.0, "cash": 90.0, "ppe": 690.0}


def make_book() -> rt.Book:
    b = rt.Book()
    b.flows[("FY", E0)] = dict(Y0)
    b.flows[("FY", E1)] = dict(Y1)
    b.flows[("FY", E2)] = {"revenue": 800.0, "pat": 140.0, "cfo": 150.0}
    b.flows[("FY", E3)] = {"revenue": 700.0, "pat": 120.0, "cfo": 110.0}
    b.instants[E0] = dict(B0)
    b.instants[E1] = dict(B1)
    return b


def test_div_and_helpers() -> None:
    assert rt.div(1, 0) is None and rt.div(None, 2) is None and rt.div(3, 2) == 1.5
    assert rt.cogs({"revenue": 10.0}) == 0  # service company: no materials lines
    assert rt.cogs({"cost_materials": 5.0}) is None  # no revenue → undefined
    assert rt.borrowings({}) is None and rt.borrowings({"borrowings_current": 5.0}) == 5.0
    assert rt.total_liabilities({"total_assets": 10.0, "total_equity": 4.0}) == 6.0
    assert rt.shares_outstanding({"paid_up_capital": 100.0, "face_value": 10.0}) == 10.0


def test_piotroski_by_hand() -> None:
    y0, y1 = make_book().year(E0), make_book().year(E1)
    score, c = rt.piotroski(y0, y1)
    # roa 210/2000=.105>0 ✓; cfo 260>0 ✓; roa .105 > 165/1900=.0868 ✓; cfo 260>pat 210 ✓;
    # leverage 200/2000=.10 < 260/1900=.1368 ✓; current ratio 900/400=2.25 > 800/420=1.905 ✓;
    # shares 10 ≤ 10 ✓; gross margin 600/1000=.6 > 520/900=.578 ✓; asset turnover .5 > .4737 ✓
    assert all(c.values()) and score == 9
    y0_bad = dict(y0, cfo=100.0)  # cfo < pat → accrual criterion fails
    assert rt.piotroski(y0_bad, y1)[0] == 8
    assert rt.piotroski({k: v for k, v in y0.items() if k != "current_assets"}, y1)[0] is None


def test_altman_by_hand() -> None:
    y0 = make_book().year(E0)
    z, _ = rt.altman_z(y0, market_cap=5000.0)
    expected = (1.2 * (900 - 400) / 2000 + 1.4 * 1100 / 2000 + 3.3 * (280 + 20) / 2000 + 0.6 * 5000 / 800
                + 1.0 * 1000 / 2000)
    assert z is not None and math.isclose(z, expected)
    assert rt.altman_z(y0, None)[0] is None


def test_beneish_by_hand() -> None:
    y0, y1 = make_book().year(E0), make_book().year(E1)
    m, v = rt.beneish_m(y0, y1)
    dsri = (150 / 1000) / (140 / 900)
    gmi = (520 / 900) / (600 / 1000)
    aqi = (1 - (900 + 700) / 2000) / (1 - (800 + 690) / 1900)
    sgi = 1000 / 900
    depi = (45 / (45 + 690)) / (50 / (50 + 700))
    sgai = ((150 + 100) / 1000) / ((140 + 90) / 900)
    lvgi = ((400 + 200) / 2000) / ((420 + 260) / 1900)
    tata = (210 - 260) / 2000
    exp = (-4.84 + 0.920 * dsri + 0.528 * gmi + 0.404 * aqi + 0.892 * sgi + 0.115 * depi - 0.172 * sgai
           + 4.679 * tata - 0.327 * lvgi)
    assert m is not None and math.isclose(m, exp) and math.isclose(v["tata"], tata)  # type: ignore[arg-type]


def test_accruals() -> None:
    y0, y1 = make_book().year(E0), make_book().year(E1)
    assert math.isclose(rt.accruals_ratio(y0, y1), (210 - 260) / 1950)  # type: ignore[arg-type]
    assert math.isclose(rt.accruals_ratio(y0, None), (210 - 260) / 2000)  # type: ignore[arg-type]


def test_compute_ratios_and_valuation() -> None:
    out = rt.compute(make_book(), price=500.0, shares=10.0, is_financial=False)
    r = out["ratios"]
    assert isinstance(r, dict)
    assert r["roe"] == round(210 / 1100, 4)  # average equity (1200+1000)/2
    assert r["roce"] == round(300 / (1200 + 250), 4)
    assert r["debt_equity"] == round(250 / 1200, 4)
    assert r["interest_coverage"] == 15.0
    assert r["cfo_pat_3y"] == round((260 + 180 + 150) / (210 + 165 + 140), 3)
    assert r["revenue_cagr_3y"] == round((1000 / 700) ** (1 / 3) - 1, 4)
    assert r["pe"] == round(5000 / 210, 2)  # no quarters → TTM falls back to FY
    assert r["pb"] == round(5000 / 1200, 2)
    assert r["ev_ebitda"] == round((5000 + 250 - 120) / (280 + 20 + 50), 2)
    assert r["receivable_days"] == round(150 * 365 / 1000, 1)
    f = out["forensic"]
    assert isinstance(f, dict) and f["piotroski"] == 9 and f["altman_z"] is not None


def test_financials_skip_altman_and_missing_fy() -> None:
    out = rt.compute(make_book(), 500.0, 10.0, is_financial=True)
    assert out["forensic"]["altman_z"] is None  # type: ignore[index]
    empty = rt.compute(rt.Book(), None, None, False)
    assert empty["ratios"] == {"ebitda_margin": None, "pat_margin": None}
    assert any("no annual" in n for n in empty["notes"])  # type: ignore[union-attr]


def test_ttm_quarters_and_gaps() -> None:
    b = rt.Book()
    for e, v in [(date(2024, 6, 30), 10.0), (date(2024, 9, 30), 20.0), (date(2024, 12, 31), 30.0),
                 (date(2025, 3, 31), 40.0)]:
        b.flows[("Q", e)] = {"pat": v}
    assert rt.ttm(b, "pat") == (100.0, "TTM to 2025-03-31")
    del b.flows[("Q", date(2024, 9, 30))]
    b.flows[("Q", date(2025, 6, 30))] = {"pat": 50.0}
    b.flows[("FY", date(2025, 3, 31))] = {"pat": 99.0}
    assert rt.ttm(b, "pat") == (99.0, "FY 2025-03-31")  # last four quarters not consecutive


def test_quarter_growth() -> None:
    b = rt.Book()
    b.flows[("Q", date(2024, 6, 30))] = {"revenue": 100.0, "pat": -10.0}
    b.flows[("Q", date(2025, 3, 31))] = {"revenue": 120.0, "pat": 10.0}
    b.flows[("Q", date(2025, 6, 30))] = {"revenue": 130.0, "pat": 15.0}
    r = rt.compute(b, None, None, False)["ratios"]
    assert r["revenue_yoy"] == 0.3 and r["pat_yoy"] == 2.5  # (15 − (−10)) / |−10|  # type: ignore[index]
    assert r["revenue_qoq"] == round(10 / 120, 4)  # type: ignore[index]


# ------------------------------------------------------------------ parsers

XBRL = b"""<?xml version="1.0" encoding="UTF-8"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:in-capmkt="http://example.test/synthetic"
            xmlns:xbrldi="http://xbrl.org/2006/xbrldi">
  <xbrli:context id="Q"><xbrli:entity><xbrli:identifier scheme="x">SYN</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:startDate>2025-07-01</xbrli:startDate><xbrli:endDate>2025-09-30</xbrli:endDate></xbrli:period>
  </xbrli:context>
  <xbrli:context id="QY"><xbrli:entity><xbrli:identifier scheme="x">SYN</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:startDate>2024-07-01</xbrli:startDate><xbrli:endDate>2024-09-30</xbrli:endDate></xbrli:period>
  </xbrli:context>
  <xbrli:context id="H"><xbrli:entity><xbrli:identifier scheme="x">SYN</xbrli:identifier></xbrli:entity>
    <xbrli:period><xbrli:instant>2025-09-30</xbrli:instant></xbrli:period>
  </xbrli:context>
  <xbrli:context id="SEG"><xbrli:entity><xbrli:identifier scheme="x">SYN</xbrli:identifier>
    <xbrli:segment><xbrldi:explicitMember dimension="x:Seg">x:Retail</xbrldi:explicitMember></xbrli:segment>
    </xbrli:entity>
    <xbrli:period><xbrli:startDate>2025-07-01</xbrli:startDate><xbrli:endDate>2025-09-30</xbrli:endDate></xbrli:period>
  </xbrli:context>
  <in-capmkt:Symbol contextRef="Q">syn</in-capmkt:Symbol>
  <in-capmkt:NatureOfReportStandaloneConsolidated contextRef="Q">Consolidated</in-capmkt:NatureOfReportStandaloneConsolidated>
  <in-capmkt:RevenueFromOperations contextRef="Q" unitRef="INR" decimals="-5">5000000000</in-capmkt:RevenueFromOperations>
  <in-capmkt:RevenueFromOperations contextRef="QY" unitRef="INR" decimals="-5">4000000000</in-capmkt:RevenueFromOperations>
  <in-capmkt:RevenueFromOperations contextRef="SEG" unitRef="INR" decimals="-5">999</in-capmkt:RevenueFromOperations>
  <in-capmkt:ProfitBeforeTax contextRef="Q" unitRef="INR">1000000000</in-capmkt:ProfitBeforeTax>
  <in-capmkt:TaxExpense contextRef="Q" unitRef="INR">250000000</in-capmkt:TaxExpense>
  <in-capmkt:ProfitLossForPeriod contextRef="Q" unitRef="INR">600000000</in-capmkt:ProfitLossForPeriod>
  <in-capmkt:Assets contextRef="H" unitRef="INR">90000000000</in-capmkt:Assets>
  <in-capmkt:SomethingNew contextRef="Q" unitRef="INR">1</in-capmkt:SomethingNew>
</xbrli:xbrl>"""


def _map() -> tuple[dict[str, str], dict[str, list[str]]]:
    return p.load_xbrl_map(REPO_ROOT / "config" / "fundamentals" / "xbrl_map.yaml")


def test_xbrl_parse() -> None:
    e2i, meta = _map()
    out = p.parse_xbrl(XBRL, e2i, meta)
    got = {(f.period_type, f.period_end, f.line_item): f.value for f in out.facts}
    assert got[("Q", date(2025, 9, 30), "revenue")] == 5e9  # dimensional (segment) fact ignored
    assert got[("Q", date(2024, 9, 30), "revenue")] == 4e9  # comparative column kept
    assert got[("I", date(2025, 9, 30), "total_assets")] == 9e10
    assert all(f.consolidated and f.symbol == "syn" for f in out.facts)
    assert out.unmapped == ["SomethingNew"]
    assert any("PBT − tax − PAT" in w for w in out.warnings)  # 1000 − 250 ≠ 600


def test_xbrl_rejects_entities_and_missing_nature() -> None:
    e2i, meta = _map()
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
    with pytest.raises(p.ParseError):
        p.parse_xbrl(bomb, e2i, meta)
    with pytest.raises(p.ParseError, match="Standalone/Consolidated"):
        p.parse_xbrl(XBRL.replace(b"NatureOfReportStandaloneConsolidated", b"Other"), e2i, meta)


def test_xbrl_map_items_are_canonical() -> None:
    e2i, _ = _map()
    assert set(e2i.values()) <= rt.ALL_ITEMS


def test_statements_csv_units_and_errors() -> None:
    data = (b"symbol,period_end,period_type,consolidated,line_item,value,unit\n"
            b"syn,2025-03-31,FY,true,revenue,1234.5,INR_CR\n"
            b"syn,2025-03-31,FY,true,eps_basic,12.5,INR_CR\n"
            b"syn,2025-03-31,FY,false,pat,\"(1,000)\",INR_LAKH\n"
            b"syn,2025-03-31,XX,true,revenue,1,INR\n"
            b"syn,2025-03-31,FY,true,ebitda_magic,1,INR\n")
    out = p.parse_statements_csv(data)
    vals = {(f.line_item, f.consolidated): f.value for f in out.facts}
    assert vals[("revenue", True)] == pytest.approx(1234.5e7)
    assert vals[("eps_basic", True)] == 12.5  # per-share values never rescaled
    assert vals[("pat", False)] == -1000 * 1e5  # bracket negatives
    assert len(out.errors) == 2 and "row 5" in out.errors[0] and "unknown line_item" in out.errors[1]


def test_flows_nse_layout() -> None:
    data = (b"Category,Date,Buy Value,Sell Value,Net Value\n"
            b"FII/FPI *,27-Nov-2026,\"12,000.50\",\"13,000.00\",-999.50\n"
            b"DII **,27-Nov-2026,9000,8000,1000\n"
            b"DII **,26-Nov-2026,9000,8000,5\n")
    out = p.parse_flows(data, "PROVISIONAL")
    assert [r["category"] for r in out.rows] == ["FII", "DII"]
    assert out.rows[0]["net_cr"] == -999.5 and out.rows[0]["status"] == "PROVISIONAL"
    assert len(out.errors) == 1 and "net" in out.errors[0]


def test_deals_nse_layout() -> None:
    data = (b"Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price,Remarks\n"
            b"27-NOV-2026,abc,ABC Ltd,SOME FUND,BUY,\"1,00,000\",123.45,-\n"
            b"27-NOV-2026,abc,ABC Ltd,SOMEONE,X,10,1,-\n")
    out = p.parse_deals(data, "BULK")
    assert out.rows[0] == {"date": date(2026, 11, 27), "symbol": "ABC", "client": "SOME FUND", "side": "BUY",
                           "qty": 100000, "price": 123.45, "deal_type": "BULK"}
    assert len(out.errors) == 1


def test_events_classification() -> None:
    assert p.classify_event("To consider and approve the Financial Results for Q2") == "RESULTS"
    assert p.classify_event("Interim Dividend") == "DIVIDEND"
    assert p.classify_event("Buy back of shares") == "BUYBACK"
    assert p.classify_event("Fund raising by QIP") == "FUND_RAISING"
    assert p.classify_event("General business") == "BOARD_MEETING"
    data = b"SYMBOL,COMPANY NAME,PURPOSE,BOARD MEETING DATE\nabc,ABC,Financial Results,05-Dec-2026\nabc,ABC,x,bad\n"
    out = p.parse_events(data)
    assert out.rows[0]["event_type"] == "RESULTS" and out.rows[0]["event_date"] == date(2026, 12, 5)
    assert len(out.errors) == 1


def test_shareholding_and_surveillance() -> None:
    out = p.parse_shareholding(b"symbol,quarter_end,category,pct,pledged_pct\nabc,2025-09-30,promoter,55.5,2\n"
                               b"abc,2025-09-30,public,120,\n")
    assert out.rows[0]["category"] == "PROMOTER" and out.rows[0]["pledged_pct"] == 2.0
    assert len(out.errors) == 1
    s = p.parse_surveillance(b"Symbol,Stage\nabc,Stage I\nxyz,\n")
    assert s.rows == [{"symbol": "ABC", "stage": "Stage I"}, {"symbol": "XYZ", "stage": None}]


def test_period_type_and_dates() -> None:
    assert p.period_type_for(date(2025, 4, 1), date(2025, 6, 30)) == "Q"
    assert p.period_type_for(date(2024, 4, 1), date(2025, 3, 31)) == "FY"
    assert p.period_type_for(date(2025, 4, 1), date(2025, 5, 31)) is None
    assert p.parse_date("05/12/2026") == date(2026, 12, 5)
    with pytest.raises(p.ParseError):
        p.parse_date("2026/13/45")


# ------------------------------------------------------------------ scoring


def test_pct_rank() -> None:
    assert pct_rank([1, 2, 3, 4], 4) == 87.5 and pct_rank([], 1) == 50.0 and pct_rank([5, 5], 5) == 50.0


def _raw(sector: str, roce: float, accruals: float, piotroski: int | None = 7) -> dict:
    return {"sector": sector, "ratios": {"roce": roce, "cfo_pat_3y": 1.0, "debt_equity": 0.5, "revenue_cagr_3y": 0.1,
                                         "pe": 20.0},
            "forensic": {"piotroski": piotroski, "beneish_m": -2.5, "altman_z": 3.0, "accruals": accruals},
            "pe_history": [10.0 + i for i in range(24)]}


def test_score_c5() -> None:
    raws = {i: _raw("IT", 0.05 * (i + 1), accruals=0.01 * i) for i in range(10)}
    raws[100] = _raw("Financial Services", 0.2, 0.0)
    raws[101] = _raw("IT", 0.9, accruals=0.5, piotroski=2)
    out = score_c5(raws)
    assert out[100][0] is None  # financials sub-formula not defined
    c5, comp = out[101]
    assert comp["forensic"] == 100 - 20 - 25  # weak Piotroski + top-decile accruals
    assert comp["valuation"] == round(100 - pct_rank([10.0 + i for i in range(24)], 20.0), 1)
    assert c5 is not None and 0 <= c5 <= 100
    assert out[0][1]["rank_roce"] < out[9][1]["rank_roce"]  # higher ROCE ranks higher
    thin = score_c5({1: {"sector": "X", "ratios": {}, "forensic": {}, "pe_history": []}})
    assert thin[1][0] is None
