"""Parsers for the official files you download yourself (decision D4): XBRL results and several CSV layouts.

Pure functions over bytes: no database. CSV headers are matched after normalisation (lower-case, letters/digits only),
so both NSE's own column names and the NEXUS templates (docs/DATA_SOURCES.md) work. Anything that cannot be parsed is
reported back, never guessed.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml
from defusedxml import ElementTree

from app.fundamentals.ratios import ALL_ITEMS, PER_SHARE_ITEMS

DATE_FORMATS = ("%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d-%b-%y", "%d%b%Y")
UNIT_SCALE = {"inr": 1.0, "rs": 1.0, "rupees": 1.0, "inrlakh": 1e5, "lakh": 1e5, "lakhs": 1e5, "inrcr": 1e7,
              "crore": 1e7, "crores": 1e7, "cr": 1e7, "inrmn": 1e6, "million": 1e6}


class ParseError(ValueError):
    pass


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def parse_date(s: str) -> date:
    s = s.strip()
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    raise ParseError(f"unrecognised date {s!r}")


def parse_num(s: str) -> float:
    t = s.strip().replace(",", "").replace("₹", "")
    if t.startswith("(") and t.endswith(")"):
        t = "-" + t[1:-1]
    if t in ("", "-", "--", "NA", "N.A.", "nil"):
        raise ParseError(f"empty number {s!r}")
    return float(t)


def read_csv(data: bytes) -> list[dict[str, str]]:
    text = data.decode("utf-8-sig", errors="strict")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ParseError("CSV has no header row")
    return [{norm(k): (v or "").strip() for k, v in r.items() if k} for r in reader]


def pick(row: dict[str, str], *aliases: str) -> str | None:
    for a in aliases:
        v = row.get(a)
        if v:
            return v
    return None


def need(row: dict[str, str], name: str, *aliases: str) -> str:
    v = pick(row, *aliases)
    if v is None:
        raise ParseError(f"missing {name} (looked for columns {', '.join(aliases)})")
    return v


@dataclass
class RowErrors:
    errors: list[str] = field(default_factory=list)

    def add(self, i: int, e: Exception) -> None:
        if len(self.errors) < 50:
            self.errors.append(f"row {i + 2}: {e}")


# ------------------------------------------------------------------ statements


@dataclass
class StatementFact:
    symbol: str | None
    consolidated: bool
    period_start: date | None
    period_end: date
    period_type: str
    line_item: str
    value: float


@dataclass
class ParsedStatements:
    facts: list[StatementFact]
    unmapped: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def period_type_for(start: date, end: date) -> str | None:
    months = round(((end - start).days + 1) / 30.44)
    return {3: "Q", 6: "H", 9: "9M", 12: "FY"}.get(months)


def load_xbrl_map(path: Path) -> tuple[dict[str, str], dict[str, list[str]]]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    element_to_item: dict[str, str] = {}
    for item, names in raw["items"].items():
        if item not in ALL_ITEMS:
            raise ValueError(f"xbrl map item {item!r} is not a canonical line item")
        for n in names:
            element_to_item.setdefault(n, item)
    return element_to_item, raw.get("meta", {})


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_xbrl(data: bytes, element_to_item: dict[str, str], meta: dict[str, list[str]]) -> ParsedStatements:
    """An XBRL instance document. Only facts in contexts without dimensions (the company total) are used."""
    try:
        root = ElementTree.fromstring(data)
    except Exception as e:  # defusedxml raises on entities/DTDs too
        raise ParseError(f"not a valid XBRL/XML document: {e}") from None
    contexts: dict[str, tuple[date | None, date, bool]] = {}
    for ctx in root.iter():
        if _local(ctx.tag) != "context":
            continue
        cid = ctx.get("id")
        start = end = instant = None
        has_dim = False
        for el in ctx.iter():
            name = _local(el.tag)
            if name == "startDate":
                start = parse_date(el.text or "")
            elif name == "endDate":
                end = parse_date(el.text or "")
            elif name == "instant":
                instant = parse_date(el.text or "")
            elif name in ("explicitMember", "typedMember"):
                has_dim = True
        if cid and (end or instant):
            contexts[cid] = (start, end or instant, has_dim) if end else (None, instant, has_dim)  # type: ignore[assignment]
    text_meta: dict[str, str] = {}
    numeric: list[tuple[str, str, float]] = []
    for el in root:
        ref = el.get("contextRef")
        if ref is None:
            continue
        name = _local(el.tag)
        txt = (el.text or "").strip()
        if not txt or el.get("{http://www.w3.org/2001/XMLSchema-instance}nil") == "true":
            continue
        if el.get("unitRef") is None:
            text_meta.setdefault(name, txt)
            continue
        try:
            numeric.append((name, ref, float(txt)))
        except ValueError:
            continue
    symbol = next((text_meta[n] for n in meta.get("symbol", []) if n in text_meta), None)
    nature = next((text_meta[n] for n in meta.get("nature", []) if n in text_meta), "")
    if not nature:
        raise ParseError("filing does not state Standalone/Consolidated (NatureOfReportStandaloneConsolidated)")
    consolidated = "consolidated" in nature.lower()
    out = ParsedStatements(facts=[])
    seen: set[tuple[str, date, str]] = set()
    unmapped: set[str] = set()
    for name, ref, value in numeric:
        item = element_to_item.get(name)
        if item is None:
            unmapped.add(name)
            continue
        ctx = contexts.get(ref)
        if ctx is None or ctx[2]:
            continue
        start, end, _ = ctx
        ptype = "I" if start is None else period_type_for(start, end)
        if ptype is None:
            out.skipped.append(f"{name}: period {start}..{end} is not a quarter/half/9M/year")
            continue
        if (ptype, end, item) in seen:
            continue  # an earlier fact/alias already supplied this item for this period
        seen.add((ptype, end, item))
        out.facts.append(StatementFact(symbol, consolidated, start, end, ptype, item, value))
    out.unmapped = sorted(unmapped)
    out.warnings = consistency_warnings(out.facts)
    if not out.facts:
        raise ParseError("no mapped numeric facts found; see config/fundamentals/xbrl_map.yaml")
    return out


def parse_statements_csv(data: bytes) -> ParsedStatements:
    """NEXUS template: symbol, period_end, period_type (Q/H/9M/FY/I), consolidated, line_item, value
    [, period_start, unit]. ``unit`` is INR (default), INR_LAKH or INR_CR; per-share items are never rescaled."""
    out = ParsedStatements(facts=[])
    errs = RowErrors()
    for i, r in enumerate(read_csv(data)):
        try:
            item = need(r, "line_item", "lineitem", "item").strip().lower()
            if item not in ALL_ITEMS:
                raise ParseError(f"unknown line_item {item!r}")
            ptype = need(r, "period_type", "periodtype", "period").upper()
            if ptype not in ("Q", "H", "9M", "FY", "I"):
                raise ParseError(f"period_type must be Q/H/9M/FY/I, got {ptype!r}")
            unit = norm(pick(r, "unit", "units") or "inr")
            if unit not in UNIT_SCALE:
                raise ParseError(f"unit must be INR, INR_LAKH or INR_CR, got {unit!r}")
            scale = 1.0 if item in PER_SHARE_ITEMS else UNIT_SCALE[unit]
            cons = need(r, "consolidated", "consolidated", "basis").lower()
            if cons not in ("true", "false", "1", "0", "yes", "no", "consolidated", "standalone", "y", "n"):
                raise ParseError(f"consolidated must be true/false, got {cons!r}")
            ps = pick(r, "periodstart", "start")
            out.facts.append(StatementFact(
                symbol=need(r, "symbol", "symbol", "nsesymbol").upper(),
                consolidated=cons in ("true", "1", "yes", "consolidated", "y"),
                period_start=parse_date(ps) if ps else None,
                period_end=parse_date(need(r, "period_end", "periodend", "end")),
                period_type=ptype, line_item=item, value=parse_num(need(r, "value", "value", "amount")) * scale))
        except (ParseError, ValueError) as e:
            errs.add(i, e)
    out.errors = errs.errors
    out.warnings = consistency_warnings(out.facts)
    return out


def consistency_warnings(facts: list[StatementFact]) -> list[str]:
    """Arithmetic checks (spec §16): PBT − tax ≈ PAT; assets ≈ equity + liabilities."""
    by: dict[tuple[str | None, bool, str, date], dict[str, float]] = {}
    for f in facts:
        by.setdefault((f.symbol, f.consolidated, f.period_type, f.period_end), {})[f.line_item] = f.value
    out = []
    for (sym, cons, pt, end), it in sorted(by.items(), key=lambda kv: (str(kv[0][0]), kv[0][3])):
        tag = f"{sym or '?'} {'cons' if cons else 'stand'} {pt} {end}"
        if {"pbt", "tax", "pat"} <= it.keys():
            diff = it["pbt"] - it["tax"] - it["pat"]
            if abs(diff) > max(1e5, 0.01 * abs(it["pat"])) and "exceptional_items" not in it:
                out.append(f"{tag}: PBT − tax − PAT = {diff:,.0f} (discontinued operations or a data error)")
        if {"total_assets", "total_equity", "total_liabilities"} <= it.keys():
            diff = it["total_assets"] - it["total_equity"] - it["total_liabilities"]
            if abs(diff) > max(1e5, 0.005 * abs(it["total_assets"])):
                out.append(f"{tag}: assets − equity − liabilities = {diff:,.0f}")
    return out[:50]


# ------------------------------------------------------------------ ownership, flows, deals, lists, events


@dataclass
class Parsed:
    rows: list[dict[str, Any]]
    errors: list[str] = field(default_factory=list)


def parse_shareholding(data: bytes) -> Parsed:
    """Template: symbol, quarter_end, category (PROMOTER/PUBLIC/FII/DII/MF/...), pct [, pledged_pct]."""
    out, errs = [], RowErrors()
    for i, r in enumerate(read_csv(data)):
        try:
            pct = parse_num(need(r, "pct", "pct", "percentage", "holdingpct", "shareholdingpct"))
            if not 0 <= pct <= 100:
                raise ParseError(f"pct {pct} outside 0–100")
            pl = pick(r, "pledgedpct", "pledged", "pledgepct")
            out.append({"symbol": need(r, "symbol", "symbol").upper(),
                        "quarter_end": parse_date(need(r, "quarter_end", "quarterend", "quarter", "asof")),
                        "category": need(r, "category", "category", "shareholdercategory").upper()[:32],
                        "pct": pct, "pledged_pct": parse_num(pl) if pl else None})
        except (ParseError, ValueError) as e:
            errs.add(i, e)
    return Parsed(out, errs.errors)


def _flow_category(s: str) -> str:
    u = s.upper()
    if "FII" in u or "FPI" in u:
        return "FII"
    if "DII" in u:
        return "DII"
    raise ParseError(f"category {s!r} is neither FII/FPI nor DII")


def parse_flows(data: bytes, default_status: str) -> Parsed:
    """NSE FII/DII CSV (Category, Date, Buy Value, Sell Value, Net Value — ₹ crore) or the NEXUS template
    (date, category, buy_cr, sell_cr[, net_cr, segment, status])."""
    out, errs = [], RowErrors()
    for i, r in enumerate(read_csv(data)):
        try:
            buy = parse_num(need(r, "buy", "buyvalue", "buycr", "buy", "grosspurchase"))
            sell = parse_num(need(r, "sell", "sellvalue", "sellcr", "sell", "grosssales"))
            net_s = pick(r, "netvalue", "netcr", "net")
            net = parse_num(net_s) if net_s else buy - sell
            if abs(net - (buy - sell)) > 0.05:
                raise ParseError(f"net {net} ≠ buy − sell {buy - sell:.2f}")
            status = (pick(r, "status") or default_status).upper()
            if status not in ("PROVISIONAL", "FINAL"):
                raise ParseError(f"status must be PROVISIONAL or FINAL, got {status!r}")
            out.append({"date": parse_date(need(r, "date", "date", "tradedate")),
                        "category": _flow_category(need(r, "category", "category", "investor")),
                        "segment": (pick(r, "segment") or "CASH").upper()[:16], "buy_cr": buy, "sell_cr": sell,
                        "net_cr": round(net, 2), "status": status})
        except (ParseError, ValueError) as e:
            errs.add(i, e)
    return Parsed(out, errs.errors)


def parse_deals(data: bytes, deal_type: str) -> Parsed:
    """NSE bulk/block deal CSV (Date, Symbol, Security Name, Client Name, Buy/Sell, Quantity Traded,
    Trade Price / Wght. Avg. Price, Remarks)."""
    out, errs = [], RowErrors()
    for i, r in enumerate(read_csv(data)):
        try:
            side = need(r, "buy/sell", "buysell", "side", "transactiontype").upper()
            side = "BUY" if side.startswith("B") else "SELL" if side.startswith("S") else ""
            if not side:
                raise ParseError("Buy/Sell must start with B or S")
            qty = int(parse_num(need(r, "quantity", "quantitytraded", "quantity", "qty")))
            price = parse_num(need(r, "price", "tradepricewghtavgprice", "tradeprice", "price", "wghtavgprice"))
            if qty <= 0 or price <= 0:
                raise ParseError("quantity and price must be positive")
            out.append({"date": parse_date(need(r, "date", "date", "dealdate")),
                        "symbol": need(r, "symbol", "symbol").upper(),
                        "client": need(r, "client", "clientname", "client")[:500], "side": side, "qty": qty,
                        "price": price, "deal_type": (pick(r, "dealtype") or deal_type).upper()[:8]})
        except (ParseError, ValueError) as e:
            errs.add(i, e)
    return Parsed(out, errs.errors)


def parse_surveillance(data: bytes) -> Parsed:
    """One list snapshot (e.g. NSE's long-term ASM CSV): a Symbol column and optionally a stage."""
    out, errs = [], RowErrors()
    for i, r in enumerate(read_csv(data)):
        try:
            out.append({"symbol": need(r, "symbol", "symbol", "nsesymbol").upper(),
                        "stage": (pick(r, "stage", "asmstage", "gsmstage", "survdesc", "survcode") or None)})
        except ParseError as e:
            errs.add(i, e)
    return Parsed(out, errs.errors)


EVENT_RULES: list[tuple[str, str]] = [
    (r"financial result|quarterly result|audited result|unaudited result|\bresults?\b", "RESULTS"),
    (r"\bagm\b|annual general", "AGM"),
    (r"buy ?back", "BUYBACK"),
    (r"bonus", "BONUS"),
    (r"split|sub-?division", "SPLIT"),
    (r"right", "RIGHTS"),
    (r"dividend", "DIVIDEND"),
    (r"fund ?rais|qip|preferential", "FUND_RAISING"),
    (r"merger|amalgamation|demerger|scheme of arrangement", "MNA"),
]
EVENT_TYPES = {t for _, t in EVENT_RULES} | {"BOARD_MEETING", "EGM", "OTHER"}


def classify_event(purpose: str) -> str:
    p = purpose.lower()
    for pat, t in EVENT_RULES:
        if re.search(pat, p):
            return t
    return "BOARD_MEETING"


def parse_events(data: bytes) -> Parsed:
    """NSE board-meeting / corporate-action CSVs (SYMBOL, PURPOSE, BOARD MEETING DATE / EX-DATE ...) or the template
    (symbol, event_type, event_date, purpose). Without an event_type column the purpose text decides (rules above)."""
    out, errs = [], RowErrors()
    for i, r in enumerate(read_csv(data)):
        try:
            purpose = pick(r, "purpose", "details", "subject", "description") or ""
            et = (pick(r, "eventtype", "type") or classify_event(purpose)).upper()
            if et not in EVENT_TYPES:
                raise ParseError(f"event_type {et!r} not one of {sorted(EVENT_TYPES)}")
            out.append({"symbol": need(r, "symbol", "symbol").upper(), "event_type": et,
                        "event_date": parse_date(need(r, "event_date", "eventdate", "boardmeetingdate", "meetingdate",
                                                      "bmdate", "exdate", "date")),
                        "purpose": purpose[:1000] or None})
        except (ParseError, ValueError) as e:
            errs.add(i, e)
    return Parsed(out, errs.errors)
