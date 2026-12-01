"""Global Event Impact Engine (spec §9.1 steps 7–10, §9.5). Python computes; no LLM in this module.

Events come from (a) factor shocks detected in stored market data and (b) classified news clusters. For each event:
affected companies via transmission rules (industries / symbols / verified graph links / named companies), verified
supply-chain neighbours of named companies, and the empirically most sensitive stocks for factor shocks. Expected moves
come from sensitivities (β ± 1.96·SE × factor move) or event-study evidence; nothing is guessed when neither exists.
The priced-in test compares the abnormal return since the event with the expected range.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import IST, get_clock, to_ist
from app.db.models import (
    DocumentEntity,
    EventClassification,
    EventImpact,
    Instrument,
    KgEntity,
    KgRelationship,
    MarketEvent,
    NewsCluster,
    PaperPosition,
    WatchlistItem,
)
from app.events import factors as fx
from app.events import rules as rl
from app.events import studies as es
from app.market_data.universe import index_tokens
from app.portfolio.exposure import closes, stock_returns

ENGINE_VERSION = "impact-1.0"
CONF_W = {"low": 0.33, "medium": 0.66, "high": 1.0}
FRESH_W = {"NOT_YET_REFLECTED": 1.0, "PARTIALLY_REFLECTED": 0.6, "FULLY_REFLECTED": 0.1, "OVERREACTION": -0.3,
           "CONTRADICTORY_REACTION": 0.0, "NO_PRICE_DATA": 0.0}
NEIGHBOUR_SIGN = {"SUPPLIES_TO": 1, "CUSTOMER_OF": 1, "COMPETES_WITH": -1}
MAX_BETA_NAMES = 20
# Beta-only channel scans the whole universe, so |t| ≥ 2 would admit ~5% false positives by chance; require 3.
BETA_CHANNEL_T = 3.0


# ------------------------------------------------------------------ priced-in test


def priced_in(ar: float | None, lo: float | None, hi: float | None, direction: int) -> str:
    """Compare the abnormal return since the event (fraction) with the expected range (fractions)."""
    if ar is None:
        return "NO_PRICE_DATA"
    if ar * direction < -0.005:
        return "CONTRADICTORY_REACTION"
    if lo is None or hi is None:
        return "NOT_YET_REFLECTED" if abs(ar) < 0.005 else "PARTIALLY_REFLECTED"  # magnitude unknown
    mid = abs((lo + hi) / 2)
    extreme = max(abs(lo), abs(hi))
    a = abs(ar)
    if mid == 0 or a < 0.25 * mid:
        return "NOT_YET_REFLECTED"
    if a < 0.75 * mid:
        return "PARTIALLY_REFLECTED"
    if a <= 1.5 * extreme:
        return "FULLY_REFLECTED"
    return "OVERREACTION"


def abnormal_since(stock: dict[date, float], bench: dict[date, float], start: date, horizon: int) -> float | None:
    days = sorted(d for d in stock if d >= start and d in bench)[:horizon + 1]
    if not days:
        return None
    return round(sum(stock[d] - bench[d] for d in days), 6)


def reaction_day(ev: MarketEvent) -> tuple[date, bool]:
    if ev.kind == "factor_shock":
        f = (ev.payload or {}).get("factor", "")
        return date.fromisoformat(ev.source_ref.split(":", 1)[1]), fx.same_day(f) if f in fx.config()["factors"] \
            else False
    local = to_ist(ev.first_published_at)
    return local.date(), local.time() < time(15, 30)


def confidence(rule_status: str | None, beta_t: float | None, verified: bool, injection: bool) -> str:
    if not verified or injection:
        return "low"
    strong_beta = beta_t is not None and abs(beta_t) >= 2
    if rule_status == "VALIDATED" and (strong_beta or beta_t is None):
        return "high"
    if rule_status == "VALIDATED" or strong_beta:
        return "medium"
    return "low"


# ------------------------------------------------------------------ event detection


def detect_factor_events(db: Session, as_of: date, lookback_days: int = 3) -> list[MarketEvent]:
    out = []
    now = get_clock().now()
    for name, f in fx.config()["factors"].items():
        series = fx.factor_series(db, name, as_of - timedelta(days=420), as_of)
        for d, v, z in fx.shocks(series):
            if d < as_of - timedelta(days=lookback_days):
                continue
            ref = f"{name}:{d.isoformat()}"
            ev = db.scalar(select(MarketEvent).where(MarketEvent.kind == "factor_shock", MarketEvent.source_ref == ref))
            if ev is not None:
                out.append(ev)
                continue
            move = f"{v * 100:+.2f}%" if f["transform"] == "logret" else f"{v:+.3f}" + (
                " pp" if name == "us10y" else " (₹ thousand Cr)")
            published = datetime.combine(d, time(15, 30), IST) if f["source"] == "index" else \
                datetime.combine(d + timedelta(days=1), time(7, 0), IST)
            ev = MarketEvent(kind="factor_shock", source_ref=ref, event_type=f["event_type"],
                             headline=f"{f['label']} {move} on {d.isoformat()} (z = {z:+.1f} vs trailing 250 days)",
                             first_published_at=min(published, now), detected_at=now, verification="CONFIRMED",
                             scope="global" if f["source"] == "fred" else "market",
                             payload={"factor": name, "change": v, "z": round(z, 3), "label": f["label"],
                                      "transform": f["transform"]},
                             model_versions={"engine": ENGINE_VERSION, "detector": "zscore-250"}, updated_at=now)
            db.add(ev)
            db.flush()
            out.append(ev)
    return out


def detect_news_events(db: Session, since: datetime) -> list[MarketEvent]:
    out = []
    now = get_clock().now()
    latest: dict[int, EventClassification] = {}
    for c in db.scalars(select(EventClassification).where(EventClassification.created_at >= since - timedelta(days=7))
                        .order_by(EventClassification.created_at)):
        latest[c.cluster_id] = c
    for cid, cls in latest.items():
        if cls.event_type == "not_market_relevant":
            continue
        cluster = db.get(NewsCluster, cid)
        if cluster is None or cluster.first_published_at < since:
            continue
        companies = sorted({(e.ref, e.instrument_token) for e in db.scalars(select(DocumentEntity).where(
            DocumentEntity.cluster_id == cid, DocumentEntity.kind == "company")) if e.instrument_token})
        payload = {"sentiment": cls.sentiment, "novelty": cls.novelty, "duration": cls.duration,
                   "confidence": cls.confidence, "injection_suspected": cls.injection_suspected,
                   "companies": [{"symbol": s, "token": t} for s, t in companies], "cluster_id": cid,
                   "classification_id": cls.id}
        ref = f"cluster:{cid}"
        ev = db.scalar(select(MarketEvent).where(MarketEvent.kind == "news", MarketEvent.source_ref == ref))
        if ev is None:
            ev = MarketEvent(kind="news", source_ref=ref, event_type=cls.event_type, headline=cluster.headline,
                             first_published_at=cluster.first_published_at, detected_at=now,
                             verification=cluster.verification, scope=cls.scope, payload=payload,
                             model_versions={"engine": ENGINE_VERSION, "classifier": cls.classifier_version,
                                             "prompt": cls.prompt_version, "model": cls.model}, updated_at=now)
            db.add(ev)
            db.flush()
        else:
            ev.event_type, ev.headline, ev.verification, ev.scope, ev.payload = (
                cls.event_type, cluster.headline, cluster.verification, cls.scope, payload)
            ev.updated_at = now
        out.append(ev)
    return out


# ------------------------------------------------------------------ assessment


def _named(ev: MarketEvent) -> list[rl.Member]:
    return [rl.Member(int(c["token"]), c["symbol"], "named") for c in (ev.payload or {}).get("companies", [])]


def assess(db: Session, ev: MarketEvent, as_of: date | None = None) -> list[EventImpact]:
    as_of = as_of or to_ist(get_clock().now()).date()
    p = ev.payload or {}
    sentiment = p.get("sentiment")
    verified = ev.verification == "CONFIRMED"
    injection = bool(p.get("injection_suspected"))
    factor, move = p.get("factor"), p.get("change")
    day, same_session = reaction_day(ev)
    nifty = index_tokens(db, ["NIFTY 50"]).get("NIFTY 50")
    bench = dict(stock_returns(closes(db, nifty, day - timedelta(days=10), as_of))) if nifty else {}
    studies = es.latest_group_results(db)
    rules_db = rl.current(db)
    candidates: list[dict[str, Any]] = []
    for rule in rl.load():
        trig = rule["trigger"]
        if ev.kind == "factor_shock":
            hit = bool(factor) and move is not None and rl.matches_factor(trig, str(factor), float(move))
        else:
            hit = rl.matches_event_type(trig, ev.event_type, sentiment)
        if not hit:
            continue
        for gi, item in enumerate(rule["affected"]):
            sign = rl.direction(item["direction"], sentiment)
            if sign == 0:
                continue
            group = f"{rule['id']}:{gi}"
            st = studies.get(group)
            rule_row = rules_db.get(rule["id"])
            study_status = (st.regime_breakdown or {}).get("status") if st else None
            gstatus = study_status or (rule_row.status if rule_row else "UNVALIDATED")
            for m in rl.select_members(db, item["select"], _named(ev)):
                candidates.append({"member": m, "sign": sign, "rule_id": rule["id"], "group": group,
                                   "rule_status": gstatus, "order": 1 if m.via == "named" else 3,
                                   "path": [p.get("label") or ev.event_type, f"RULE:{rule['id']}", m.via, m.symbol],
                                   "study": st, "horizon": int(rule.get("horizon_days", 5)), "note": item.get("note")})
    # verified supply-chain neighbours of named companies (order 2, unvalidated hypothesis)
    for m in _named(ev):
        base = rl.direction("with_sentiment", sentiment)
        if base == 0:
            continue
        comp = db.scalar(select(KgEntity).where(KgEntity.type == "company", KgEntity.key == m.symbol))
        if comp is None:
            continue
        for rel in db.scalars(select(KgRelationship).where(
                KgRelationship.verified.is_(True), KgRelationship.type.in_(list(NEIGHBOUR_SIGN)),
                (KgRelationship.from_id == comp.id) | (KgRelationship.to_id == comp.id))):
            other = db.get(KgEntity, rel.to_id if rel.from_id == comp.id else rel.from_id)
            if other is None or not other.instrument_token:
                continue
            candidates.append({"member": rl.Member(int(other.instrument_token), other.key, f"graph:{rel.type}"),
                               "sign": base * NEIGHBOUR_SIGN[rel.type], "rule_id": f"graph:{rel.type}",
                               "group": None, "rule_status": "UNVALIDATED", "order": 2,
                               "path": [m.symbol, rel.type, other.key], "study": None, "horizon": 5,
                               "note": "second-order via a verified graph relationship"})
    # empirically most sensitive names for a factor shock
    if ev.kind == "factor_shock" and factor and move:
        covered = {c["member"].token for c in candidates}
        sens = fx.latest(db, factor)
        ranked = sorted(((t, s) for t, s in sens.items() if s.se and abs((s.beta or 0) / s.se) >= BETA_CHANNEL_T),
                        key=lambda ts: -abs((ts[1].beta or 0) * move))[:MAX_BETA_NAMES]
        for t, s in ranked:
            if t in covered:
                continue
            sym = db.scalar(select(Instrument.tradingsymbol).where(Instrument.instrument_token == t)) or str(t)
            candidates.append({"member": rl.Member(t, sym, f"beta:{factor}"), "sign": 1 if (s.beta or 0) * move > 0
                               else -1, "rule_id": f"beta:{factor}", "group": None, "rule_status": "EMPIRICAL",
                               "order": 3, "path": [p.get("label"), f"β({factor}) = {s.beta:+.3f}", sym],
                               "study": None, "horizon": 5, "note": "empirical sensitivity"})
    now = get_clock().now()
    out: list[EventImpact] = []
    seen: set[tuple[int, str]] = set()
    for c in candidates:
        mem: rl.Member = c["member"]
        if (mem.token, c["rule_id"]) in seen:
            continue
        seen.add((mem.token, c["rule_id"]))
        evidence: dict[str, Any] = {"selected_via": mem.via, "note": c["note"], "engine": ENGINE_VERSION,
                                    "rule_status": c["rule_status"], "event_verification": ev.verification,
                                    "injection_suspected": injection}
        lo = hi = None
        beta_t = None
        if ev.kind == "factor_shock" and factor and move:
            sv = fx.latest(db, factor, [mem.token]).get(mem.token)
            if sv and sv.beta is not None and sv.se:
                beta_t = sv.beta / sv.se
                a, b = (sv.beta - 1.96 * sv.se) * move, (sv.beta + 1.96 * sv.se) * move
                lo, hi = round(min(a, b), 5), round(max(a, b), 5)
                evidence.update(empirical_beta=sv.beta, beta_se=sv.se, beta_n=sv.n, beta_as_of=str(sv.as_of),
                                factor_move=move)
        st = c["study"]
        if st is not None and st.n:
            evidence.update(event_study_n=st.n, event_study_mean=st.mean, event_study_std=st.std,
                            event_study_p_adj=st.p_adj, event_study_window="[0,+5]", event_study_id=st.study_id)
            if lo is None and st.mean is not None and st.std is not None and \
                    (st.regime_breakdown or {}).get("status") == "VALIDATED":
                lo, hi = round(st.mean - st.std, 5), round(st.mean + st.std, 5)
        if lo is not None and hi is not None and (lo + hi) / 2 * c["sign"] < 0 and c["order"] != 3:
            evidence["disagreement"] = "rule direction disagrees with the empirical sensitivity"
        stock = dict(stock_returns(closes(db, mem.token, day - timedelta(days=10), as_of)))
        start = next((d for d in sorted(bench) if d > day or (same_session and d == day)), None)
        ar = abnormal_since(stock, bench, start, c["horizon"]) if start else None
        status = priced_in(ar, lo, hi, c["sign"])
        conf = confidence(c["rule_status"], beta_t, verified, injection)
        imp = db.scalar(select(EventImpact).where(EventImpact.event_id == ev.id,
                                                  EventImpact.instrument_token == mem.token,
                                                  EventImpact.rule_id == c["rule_id"]))
        if imp is None:
            imp = EventImpact(event_id=ev.id, instrument_token=mem.token, symbol=mem.symbol, rule_id=c["rule_id"])
            db.add(imp)
        imp.order, imp.relationship_path = c["order"], [str(x) for x in c["path"] if x]
        imp.expected_direction = "positive" if c["sign"] > 0 else "negative"
        imp.move_lo, imp.move_hi, imp.horizon_days = lo, hi, c["horizon"]
        imp.evidence, imp.priced_in_status, imp.abnormal_return = evidence, status, ar
        imp.confidence, imp.rule_status, imp.computed_at = conf, c["rule_status"], now
        out.append(imp)
    db.flush()
    return out


# ------------------------------------------------------------------ C4 and alerts


def c4(db: Session, token: int, as_of: datetime | None = None,
       horizon_days: int = 5) -> tuple[float, list[dict[str, Any]]]:
    """SCORING.md C4: 50 + 25·clip(Σ dir·conf·status_w·fresh, −2, 2); UNVERIFIED or injection-flagged events add 0."""
    as_of = as_of or get_clock().now()
    rows = db.execute(select(EventImpact, MarketEvent).join(MarketEvent, MarketEvent.id == EventImpact.event_id).where(
        EventImpact.instrument_token == token, MarketEvent.first_published_at >= as_of - timedelta(days=horizon_days),
        MarketEvent.first_published_at <= as_of)).all()
    parts, total = [], 0.0
    for imp, ev in rows:
        if ev.verification != "CONFIRMED" or (ev.payload or {}).get("injection_suspected"):
            s = 0.0
        else:
            s = (1 if imp.expected_direction == "positive" else -1) * CONF_W.get(imp.confidence, 0.33) * \
                (1.0 if imp.rule_status in ("VALIDATED", "EMPIRICAL") else 0.25) * FRESH_W.get(imp.priced_in_status, 0)
        total += s
        parts.append({"event_id": ev.id, "headline": ev.headline, "rule_id": imp.rule_id, "contribution": round(s, 3)})
    return round(50 + 25 * max(-2.0, min(2.0, total)), 1), parts


def alert_material(db: Session, impacts: list[EventImpact], events: dict[int, MarketEvent]) -> int:
    from app.notifications.alerts import enqueue

    held = set(db.scalars(select(PaperPosition.instrument_token).where(PaperPosition.qty != 0)))
    watch = set(db.scalars(select(WatchlistItem.instrument_token)))
    n = 0
    for imp in impacts:
        ev = events.get(imp.event_id)
        if ev is None or ev.verification != "CONFIRMED" or imp.confidence == "low":
            continue
        if imp.priced_in_status not in ("NOT_YET_REFLECTED", "PARTIALLY_REFLECTED"):
            continue
        if imp.instrument_token not in held | watch:
            continue
        where = "HELD (paper)" if imp.instrument_token in held else "watchlist"
        rng = "" if imp.move_lo is None or imp.move_hi is None else \
            f" expected {imp.move_lo * 100:+.1f}%…{imp.move_hi * 100:+.1f}%"
        if enqueue(db, "event_impact", f"Event impact · {imp.symbol} ({where})\n{ev.headline}\n"
                   f"{imp.expected_direction}{rng} over {imp.horizon_days}d · {imp.priced_in_status} · "
                   f"confidence {imp.confidence} · rule {imp.rule_id} ({imp.rule_status})",
                   priority="high" if imp.instrument_token in held else "normal",
                   dedup_key=f"impact:{ev.id}:{imp.instrument_token}", window_minutes=24 * 60):
            n += 1
    return n


def run(db: Session, as_of: date | None = None) -> dict[str, int]:
    as_of = as_of or to_ist(get_clock().now()).date()
    rl.sync(db)
    events = detect_factor_events(db, as_of) + detect_news_events(db, get_clock().now() - timedelta(days=3))
    impacts: list[EventImpact] = []
    for ev in events:
        impacts += assess(db, ev, as_of)
    alerts = alert_material(db, impacts, {e.id: e for e in events})
    return {"events": len(events), "impacts": len(impacts), "alerts": alerts}
