"""Deterministic ratios and forensic scores from point-in-time statements (formula version ``fund-1.0``).

Pure functions: no database, no clock. Inputs are a :class:`Book` (the statements a reader could have seen at one
moment) and, for valuation, a price and share count. Every ratio is ``None`` when an input is missing; nothing is
imputed. Formulas are documented in docs/SCORING.md (C5) and docs/ASSUMPTIONS.md (Phase 9).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

FORMULA_VERSION = "fund-1.0"

# Canonical line items. Flow items belong to a period (Q/H/9M/FY); instant items to a balance-sheet date (I).
FLOW_ITEMS = {
    "revenue", "other_income", "total_income", "cost_materials", "purchases_stock", "change_inventories",
    "employee_cost", "finance_costs", "depreciation", "other_expenses", "total_expenses", "exceptional_items", "pbt",
    "tax", "pat", "pat_owners", "eps_basic", "eps_diluted", "cfo", "capex", "dividends_paid",
}
INSTANT_ITEMS = {
    "total_assets", "current_assets", "current_liabilities", "total_liabilities", "total_equity",
    "equity_share_capital", "other_equity", "borrowings_noncurrent", "borrowings_current", "trade_receivables",
    "inventories", "trade_payables", "cash", "ppe",
}
# Reported alongside results; stored with whatever period the filing gives them.
SHARE_ITEMS = {"paid_up_capital", "face_value"}
PER_SHARE_ITEMS = {"eps_basic", "eps_diluted", "face_value"}  # never rescaled by a unit multiplier
ALL_ITEMS = FLOW_ITEMS | INSTANT_ITEMS | SHARE_ITEMS

Items = dict[str, float]


@dataclass
class Book:
    """Statements for one company and one basis (consolidated or standalone)."""

    flows: dict[tuple[str, date], Items] = field(default_factory=dict)  # (period_type, period_end) -> items
    instants: dict[date, Items] = field(default_factory=dict)  # balance-sheet date -> items
    published: dict[tuple[str, date], str] = field(default_factory=dict)  # first publication per period (ISO)

    def fy_ends(self) -> list[date]:
        return sorted(e for (t, e) in self.flows if t == "FY")

    def quarter_ends(self) -> list[date]:
        return sorted(e for (t, e) in self.flows if t == "Q")

    def year(self, fy_end: date) -> Items:
        """FY flows merged with the balance sheet at the FY end (instant values win only where flows lack them)."""
        out = dict(self.instants.get(fy_end, {}))
        out.update(self.flows.get(("FY", fy_end), {}))
        return out


def div(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b


def _sub(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b


def _add(*xs: float | None) -> float | None:
    return None if any(x is None for x in xs) else sum(x for x in xs if x is not None)


def _months_apart(a: date, b: date) -> int:
    return abs((a.year - b.year) * 12 + a.month - b.month)


def prior_fy(book: Book, fy_end: date, years: int = 1) -> date | None:
    for e in book.fy_ends():
        if _months_apart(e, fy_end) == 12 * years and e < fy_end:
            return e
    return None


def ebit(y: Items) -> float | None:
    return _add(y.get("pbt"), y.get("finance_costs"))


def cogs(y: Items) -> float | None:
    """Materials + traded goods + inventory change. Service companies report none of these: COGS = 0."""
    parts = [y.get(k) for k in ("cost_materials", "purchases_stock", "change_inventories")]
    if y.get("revenue") is None:
        return None
    return sum(p for p in parts if p is not None)


def borrowings(y: Items) -> float | None:
    nc, c = y.get("borrowings_noncurrent"), y.get("borrowings_current")
    if nc is None and c is None:
        return None
    return (nc or 0.0) + (c or 0.0)


def total_liabilities(y: Items) -> float | None:
    if y.get("total_liabilities") is not None:
        return y["total_liabilities"]
    return _sub(y.get("total_assets"), y.get("total_equity"))


def gross_margin(y: Items) -> float | None:
    return div(_sub(y.get("revenue"), cogs(y)), y.get("revenue"))


def shares_outstanding(items: Items) -> float | None:
    return div(items.get("paid_up_capital"), items.get("face_value"))


def ttm(book: Book, item: str) -> tuple[float | None, str]:
    """Trailing twelve months: the last four consecutive quarters if available, else the latest FY."""
    qs = book.quarter_ends()
    fys = book.fy_ends()
    if len(qs) >= 4:
        last4 = qs[-4:]
        consecutive = all(_months_apart(last4[i + 1], last4[i]) == 3 for i in range(3))
        vals = [book.flows[("Q", e)].get(item) for e in last4]
        if consecutive and all(v is not None for v in vals) and (not fys or last4[-1] >= fys[-1]):
            return sum(v for v in vals if v is not None), f"TTM to {last4[-1].isoformat()}"
    if fys:
        return book.flows[("FY", fys[-1])].get(item), f"FY {fys[-1].isoformat()}"
    return None, "none"


def latest_shares(book: Book) -> float | None:
    periods = sorted({*book.flows, *(("I", e) for e in book.instants)}, key=lambda k: k[1])
    for key in reversed(periods):
        items = book.instants.get(key[1], {}) if key[0] == "I" else book.flows.get(key, {})
        s = shares_outstanding(items)
        if s:
            return s
    return None


def piotroski(y0: Items, y1: Items) -> tuple[int | None, dict[str, bool | None]]:
    """Piotroski F-score (0–9). ROA and asset turnover use year-end assets (documented simplification).

    The score is reported only when all nine criteria can be evaluated.
    """
    roa0, roa1 = div(y0.get("pat"), y0.get("total_assets")), div(y1.get("pat"), y1.get("total_assets"))
    lev0 = div(y0.get("borrowings_noncurrent", 0.0 if y0.get("total_assets") else None), y0.get("total_assets"))
    lev1 = div(y1.get("borrowings_noncurrent", 0.0 if y1.get("total_assets") else None), y1.get("total_assets"))
    cr0 = div(y0.get("current_assets"), y0.get("current_liabilities"))
    cr1 = div(y1.get("current_assets"), y1.get("current_liabilities"))
    sh0, sh1 = shares_outstanding(y0), shares_outstanding(y1)
    gm0, gm1 = gross_margin(y0), gross_margin(y1)
    at0, at1 = div(y0.get("revenue"), y0.get("total_assets")), div(y1.get("revenue"), y1.get("total_assets"))

    def gt(a: float | None, b: float | None) -> bool | None:
        return None if a is None or b is None else a > b

    c: dict[str, bool | None] = {
        "roa_positive": None if roa0 is None else roa0 > 0,
        "cfo_positive": None if y0.get("cfo") is None else y0["cfo"] > 0,
        "roa_improved": gt(roa0, roa1),
        "cfo_exceeds_pat": gt(y0.get("cfo"), y0.get("pat")),
        "leverage_fell": gt(lev1, lev0),
        "current_ratio_rose": gt(cr0, cr1),
        "no_dilution": None if sh0 is None or sh1 is None else sh0 <= sh1 * 1.0001,
        "gross_margin_rose": gt(gm0, gm1),
        "asset_turnover_rose": gt(at0, at1),
    }
    if any(v is None for v in c.values()):
        return None, c
    return sum(1 for v in c.values() if v), c


def altman_z(y0: Items, market_cap: float | None) -> tuple[float | None, dict[str, float | None]]:
    """Original Altman Z (public manufacturers). Retained earnings proxied by Ind-AS 'other equity'."""
    ta = y0.get("total_assets")
    parts = {
        "wc_ta": div(_sub(y0.get("current_assets"), y0.get("current_liabilities")), ta),
        "re_ta": div(y0.get("other_equity"), ta),
        "ebit_ta": div(ebit(y0), ta),
        "mve_tl": div(market_cap, total_liabilities(y0)),
        "sales_ta": div(y0.get("revenue"), ta),
    }
    if any(v is None for v in parts.values()):
        return None, parts
    w = {"wc_ta": 1.2, "re_ta": 1.4, "ebit_ta": 3.3, "mve_tl": 0.6, "sales_ta": 1.0}
    return sum(w[k] * v for k, v in parts.items() if v is not None), parts


def beneish_m(y0: Items, y1: Items) -> tuple[float | None, dict[str, float | None]]:
    """Beneish eight-variable M-score. SG&A proxied by employee cost + other expenses (Ind-AS has no SG&A line)."""

    def sga(y: Items) -> float | None:
        return _add(y.get("employee_cost"), y.get("other_expenses"))

    def aq(y: Items) -> float | None:
        r = div(_add(y.get("current_assets"), y.get("ppe")), y.get("total_assets"))
        return None if r is None else 1 - r

    def dep_rate(y: Items) -> float | None:
        return div(y.get("depreciation"), _add(y.get("depreciation"), y.get("ppe")))

    def lev(y: Items) -> float | None:
        return div(_add(y.get("current_liabilities"), y.get("borrowings_noncurrent")), y.get("total_assets"))

    v = {
        "dsri": div(div(y0.get("trade_receivables"), y0.get("revenue")), div(y1.get("trade_receivables"),
                                                                             y1.get("revenue"))),
        "gmi": div(gross_margin(y1), gross_margin(y0)),
        "aqi": div(aq(y0), aq(y1)),
        "sgi": div(y0.get("revenue"), y1.get("revenue")),
        "depi": div(dep_rate(y1), dep_rate(y0)),
        "sgai": div(div(sga(y0), y0.get("revenue")), div(sga(y1), y1.get("revenue"))),
        "lvgi": div(lev(y0), lev(y1)),
        "tata": div(_sub(y0.get("pat"), y0.get("cfo")), y0.get("total_assets")),
    }
    if any(x is None for x in v.values()):
        return None, v
    m = (-4.84 + 0.920 * v["dsri"] + 0.528 * v["gmi"] + 0.404 * v["aqi"] + 0.892 * v["sgi"]  # type: ignore[operator]
         + 0.115 * v["depi"] - 0.172 * v["sgai"] + 4.679 * v["tata"] - 0.327 * v["lvgi"])  # type: ignore[operator]
    return m, v


def accruals_ratio(y0: Items, y1: Items | None) -> float | None:
    """(PAT − CFO) / average total assets (year-end assets if the prior year is missing)."""
    ta0 = y0.get("total_assets")
    ta1 = y1.get("total_assets") if y1 else None
    avg = (ta0 + ta1) / 2 if ta0 is not None and ta1 is not None else ta0
    return div(_sub(y0.get("pat"), y0.get("cfo")), avg)


def _r(x: float | None, d: int = 4) -> float | None:
    return None if x is None else round(x, d)


def compute(book: Book, price: float | None, shares: float | None, is_financial: bool) -> dict[str, object]:
    """All ratios and forensic scores visible in ``book``. ``price`` is the close on the as-of date."""
    fys = book.fy_ends()
    out: dict[str, object] = {"ratios": {}, "forensic": {}, "inputs": {}, "notes": []}
    ratios: dict[str, float | None] = {}
    forensic: dict[str, object] = {}
    inputs: dict[str, object] = {}
    notes: list[str] = []
    out.update(ratios=ratios, forensic=forensic, inputs=inputs, notes=notes)

    rev_ttm, basis_rev = ttm(book, "revenue")
    pat_ttm, basis_pat = ttm(book, "pat")
    pbt_ttm, _ = ttm(book, "pbt")
    fin_ttm, _ = ttm(book, "finance_costs")
    dep_ttm, _ = ttm(book, "depreciation")
    ebit_ttm = _add(pbt_ttm, fin_ttm)
    ebitda_ttm = _add(ebit_ttm, dep_ttm)
    inputs.update(revenue_ttm=rev_ttm, pat_ttm=pat_ttm, ebitda_ttm=ebitda_ttm, ttm_basis=basis_pat,
                  revenue_basis=basis_rev, price=price, shares=shares)
    ratios["ebitda_margin"] = _r(div(ebitda_ttm, rev_ttm))
    ratios["pat_margin"] = _r(div(pat_ttm, rev_ttm))

    qs = book.quarter_ends()
    if qs:
        q0 = qs[-1]
        yago = next((e for e in qs if _months_apart(e, q0) == 12 and e < q0), None)
        qprev = next((e for e in qs if _months_apart(e, q0) == 3 and e < q0), None)
        for item in ("revenue", "pat", "eps_basic"):
            cur = book.flows[("Q", q0)].get(item)
            ratios[f"{item}_yoy"] = _r(div(_sub(cur, book.flows[("Q", yago)].get(item) if yago else None),
                                           abs(book.flows[("Q", yago)].get(item) or 0) if yago else None))
            ratios[f"{item}_qoq"] = _r(div(_sub(cur, book.flows[("Q", qprev)].get(item) if qprev else None),
                                           abs(book.flows[("Q", qprev)].get(item) or 0) if qprev else None))
        inputs["latest_quarter"] = q0.isoformat()

    mcap = price * shares if price is not None and shares else None
    inputs["market_cap"] = mcap
    if not fys:
        notes.append("no annual (FY) statements: balance-sheet ratios and forensic scores unavailable")
        if mcap is not None and pat_ttm is not None and pat_ttm > 0:
            ratios["pe"] = _r(mcap / pat_ttm, 2)
        return out

    e0 = fys[-1]
    e1 = prior_fy(book, e0)
    e3 = prior_fy(book, e0, 3)
    y0 = book.year(e0)
    y1 = book.year(e1) if e1 else None
    inputs["fy"] = e0.isoformat()
    eq0 = y0.get("total_equity")
    eq_avg = (eq0 + y1["total_equity"]) / 2 if eq0 is not None and y1 and y1.get("total_equity") is not None else eq0
    debt0 = borrowings(y0)
    cap_emp = _add(eq0, debt0)
    ratios["roe"] = _r(div(y0.get("pat"), eq_avg))
    ratios["roce"] = _r(div(ebit(y0), cap_emp))
    ratios["roa"] = _r(div(y0.get("pat"), y0.get("total_assets")))
    ratios["debt_equity"] = _r(div(debt0, eq0))
    ratios["interest_coverage"] = _r(div(ebit(y0), y0.get("finance_costs")), 2)
    ratios["current_ratio"] = _r(div(y0.get("current_assets"), y0.get("current_liabilities")), 3)
    ratios["net_debt_ebitda"] = _r(div(_sub(debt0, y0.get("cash")), _add(ebit(y0), y0.get("depreciation"))), 2)
    ratios["cfo_pat"] = _r(div(y0.get("cfo"), y0.get("pat")), 3)
    c = cogs(y0)
    ratios["receivable_days"] = _r(div((y0.get("trade_receivables") or 0) * 365, y0.get("revenue"))
                                   if y0.get("trade_receivables") is not None else None, 1)
    ratios["inventory_days"] = _r(div(y0["inventories"] * 365, c) if y0.get("inventories") is not None else None, 1)
    ratios["payable_days"] = _r(div(y0["trade_payables"] * 365, c) if y0.get("trade_payables") is not None else None,
                                1)
    ratios["capex_intensity"] = _r(div(y0.get("capex"), y0.get("revenue")))
    fcf = _sub(y0.get("cfo"), y0.get("capex"))
    inputs["fcf_fy"] = fcf

    # 3-year windows
    ends3 = [e for e in (e0, e1, prior_fy(book, e0, 2)) if e is not None]
    if len(ends3) == 3:
        cfo3 = [book.year(e).get("cfo") for e in ends3]
        pat3 = [book.year(e).get("pat") for e in ends3]
        if all(v is not None for v in cfo3 + pat3):
            ratios["cfo_pat_3y"] = _r(div(sum(cfo3), sum(pat3)), 3)  # type: ignore[arg-type]
    if e3:
        r0, r3 = y0.get("revenue"), book.year(e3).get("revenue")
        ratios["revenue_cagr_3y"] = _r((r0 / r3) ** (1 / 3) - 1) if r0 and r3 and r0 > 0 and r3 > 0 else None
        p0, p3 = y0.get("pat"), book.year(e3).get("pat")
        ratios["pat_cagr_3y"] = _r((p0 / p3) ** (1 / 3) - 1) if p0 and p3 and p0 > 0 and p3 > 0 else None

    # Valuation
    if mcap is not None:
        ratios["pe"] = _r(mcap / pat_ttm, 2) if pat_ttm is not None and pat_ttm > 0 else None
        ratios["pb"] = _r(mcap / eq0, 2) if eq0 is not None and eq0 > 0 else None
        ev = _add(mcap, debt0 if debt0 is not None else 0.0, -(y0.get("cash") or 0.0))
        ratios["ev_ebitda"] = _r(div(ev, ebitda_ttm), 2) if ebitda_ttm and ebitda_ttm > 0 else None
        ratios["fcf_yield"] = _r(div(fcf, mcap))
        growth, pe = ratios.get("pat_cagr_3y"), ratios.get("pe")
        ratios["peg"] = _r(pe / (growth * 100), 2) if pe and growth and growth > 0 else None

    # Forensic
    if y1:
        f, fc = piotroski(y0, y1)
        forensic["piotroski"] = f
        forensic["piotroski_criteria"] = fc
        m, mv = beneish_m(y0, y1)
        forensic["beneish_m"] = _r(m, 3)
        forensic["beneish_vars"] = {k: _r(v, 4) for k, v in mv.items()}
    else:
        notes.append("only one FY available: Piotroski and Beneish need two")
    forensic["accruals"] = _r(accruals_ratio(y0, y1))
    if is_financial:
        forensic["altman_z"] = None
        notes.append("Altman Z not applied to financial companies")
    else:
        z, zp = altman_z(y0, mcap)
        forensic["altman_z"] = _r(z, 3)
        forensic["altman_parts"] = {k: _r(v, 4) for k, v in zp.items()}
    return out
