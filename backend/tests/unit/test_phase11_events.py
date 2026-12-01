# ruff: noqa: E501  (synthetic fixtures read better unwrapped)
"""Phase 11 unit tests: shock detection (no look-ahead), event-study maths, status rules, priced-in classification,
confidence, rule matching and config consistency, extractor claim validation. All inputs are SYNTHETIC."""

from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pytest

from app.agents import classifier
from app.agents.extractor import validate_claim
from app.events import factors as fx
from app.events import rules as rl
from app.events import studies as es
from app.events.impact import abnormal_since, confidence, priced_in

D0 = date(2025, 1, 1)


def series(vals: list[float]) -> list[tuple[date, float]]:
    return [(D0 + timedelta(days=i), v) for i, v in enumerate(vals)]


def test_zscores_use_only_the_past() -> None:
    rng = np.random.default_rng(1)
    vals = list(rng.normal(0, 0.01, 200))
    vals[150] = 0.08
    z = dict((d, zz) for d, _, zz in fx.zscores(series(vals)))
    d150 = D0 + timedelta(days=150)
    hist = vals[:150]
    expected = (0.08 - np.mean(hist)) / np.std(hist, ddof=1)
    assert math.isclose(z[d150], expected)
    assert D0 + timedelta(days=10) not in z  # needs 60 prior observations
    # a later outlier must not change an earlier z (no look-ahead)
    vals2 = vals.copy()
    vals2[190] = 0.5
    z2 = dict((d, zz) for d, _, zz in fx.zscores(series(vals2)))
    assert math.isclose(z2[d150], z[d150])
    assert [d for d, _, _ in fx.shocks(series(vals), 4.0)] == [d150]


def test_car_and_reaction_index() -> None:
    days = [D0 + timedelta(days=i) for i in range(10)]
    bench = {d: 0.001 for d in days}
    rets = {1: {d: 0.002 for d in days}, 2: {d: 0.004 for d in days}, 3: {d: 0.0 for d in days[:3]}}
    # members 1 and 2 have the window; 3 is missing days → excluded
    assert math.isclose(es.car(rets, bench, days, 2, [1, 2, 3], 0, 1), ((0.001 * 2) + (0.003 * 2)) / 2)
    assert es.car(rets, bench, days, 8, [1], 0, 5) is None  # window runs past the data
    assert es.reaction_index(days, days[3], same_session=True) == 3
    assert es.reaction_index(days, days[3], same_session=False) == 4


def test_summarise_and_classify() -> None:
    vals = [0.01] * 25 + [-0.002] * 5  # sign-adjusted: positive = expected direction
    s = es.summarise(vals, direction=-1)
    assert s["n"] == 30 and s["mean"] < 0 and s["hit_rate"] == round(25 / 30, 4)  # mean reported in raw direction
    assert es.classify({"n": 10, "hit_rate": 0.6, "p_raw": 0.01, "p_adj": 0.01}, [])[0] == "UNVALIDATED"
    assert es.classify({"n": 30, "hit_rate": 0.8, "p_raw": 0.001, "p_adj": 0.02}, [0.01, 0.02])[0] == "VALIDATED"
    assert es.classify({"n": 30, "hit_rate": 0.8, "p_raw": 0.2, "p_adj": 0.4}, [0.01])[0] == "UNVALIDATED"
    assert es.classify({"n": 30, "hit_rate": 0.8, "p_raw": 0.001, "p_adj": 0.02}, [-0.01, -0.02, 0.001])[0] == "DECAYING"


def test_priced_in() -> None:
    lo, hi = -0.03, -0.01  # expected −1%…−3%, mid −2%
    assert priced_in(None, lo, hi, -1) == "NO_PRICE_DATA"
    assert priced_in(0.02, lo, hi, -1) == "CONTRADICTORY_REACTION"
    assert priced_in(-0.002, lo, hi, -1) == "NOT_YET_REFLECTED"
    assert priced_in(-0.01, lo, hi, -1) == "PARTIALLY_REFLECTED"
    assert priced_in(-0.025, lo, hi, -1) == "FULLY_REFLECTED"
    assert priced_in(-0.08, lo, hi, -1) == "OVERREACTION"
    assert priced_in(-0.002, None, None, -1) == "NOT_YET_REFLECTED"
    assert priced_in(-0.02, None, None, -1) == "PARTIALLY_REFLECTED"


def test_abnormal_since() -> None:
    days = [D0 + timedelta(days=i) for i in range(6)]
    stock = {d: 0.01 for d in days}
    bench = {d: 0.004 for d in days}
    assert math.isclose(abnormal_since(stock, bench, days[2], 1), 0.012)  # two sessions × 0.6%
    assert abnormal_since(stock, bench, D0 + timedelta(days=30), 5) is None


def test_confidence() -> None:
    assert confidence("VALIDATED", 3.0, True, False) == "high"
    assert confidence("VALIDATED", 1.0, True, False) == "medium"
    assert confidence("UNVALIDATED", 2.5, True, False) == "medium"
    assert confidence("UNVALIDATED", None, True, False) == "low"
    assert confidence("VALIDATED", 5.0, False, False) == "low"  # unverified event
    assert confidence("VALIDATED", 5.0, True, True) == "low"  # injection-flagged


def test_rule_matching() -> None:
    assert rl.matches_factor({"type": "factor_move", "factor": "brent", "direction": "up"}, "brent", 0.05)
    assert not rl.matches_factor({"type": "factor_move", "factor": "brent", "direction": "up"}, "brent", -0.05)
    assert rl.matches_event_type({"type": "event_type", "event_types": ["company.*"]}, "company.order_win", None)
    trig = {"type": "event_type", "event_types": ["macro_india.rate_decision"], "sentiment": "positive"}
    assert rl.matches_event_type(trig, "macro_india.rate_decision", "positive")
    assert not rl.matches_event_type(trig, "macro_india.rate_decision", "negative")
    assert rl.direction("with_sentiment", "negative") == -1 and rl.direction("with_sentiment", "mixed") == 0


def test_rules_config_is_consistent() -> None:
    factors = fx.config()["factors"]
    _, types = classifier.taxonomy()
    for r in rl.load():
        t = r["trigger"]
        if t["type"] == "factor_move":
            assert t["factor"] in factors, r["id"]
        else:
            for pat in t["event_types"]:
                assert pat.endswith("*") or pat in types, (r["id"], pat)
        for item in r["affected"]:
            assert item["direction"] in ("positive", "negative", "with_sentiment"), r["id"]
            assert set(item["select"]) <= {"industries", "symbols", "graph", "named"}, r["id"]
    assert fx.sector_index_for("information technology") == "NIFTY IT" and fx.sector_index_for(None) is None


def test_extractor_claim_validation() -> None:
    pages = {3: "Segment information. North America contributed 52% of revenue in FY25, Europe 30%."}
    good = {"rel_type": "REVENUE_EXPOSURE", "to_type": "country", "to_name": "North America", "weight": 52,
            "unit": "pct_revenue", "page": 3, "quote": "North America contributed 52% of revenue", "confidence": 0.9}
    ok, why = validate_claim(good, pages)
    assert ok is not None and ok["weight"] == 52 and why is None
    wrong_num, _ = validate_claim({**good, "weight": 60}, pages)
    assert wrong_num is not None and wrong_num["weight"] is None  # number not in the quote → dropped, claim kept
    assert validate_claim({**good, "page": 4}, pages)[1] == "page 4 not in this batch"
    assert validate_claim({**good, "quote": "Asia contributed 52% of revenue"}, pages)[1] == \
        "quote not found on the cited page"
    assert validate_claim({**good, "quote": "52%"}, pages)[1] == "quote shorter than 20 characters"
    spaced, _ = validate_claim({**good, "quote": "North   America\ncontributed 52%  of revenue", "weight": -1}, pages)
    assert spaced is not None and spaced["weight"] is None


@pytest.mark.parametrize("move,lo,hi", [(0.06, -0.3, -0.1)])
def test_beta_range_arithmetic(move: float, lo: float, hi: float) -> None:
    beta, se = -0.2, 0.05
    a, b = (beta - 1.96 * se) * move, (beta + 1.96 * se) * move
    assert math.isclose(min(a, b), (beta - 1.96 * se) * move) and min(a, b) < max(a, b) < 0
