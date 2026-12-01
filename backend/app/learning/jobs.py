"""Post-market learning job (spec §33: "signal outcome evaluation, strategy metrics and drift checks, calibration
updates"): outcomes → calibration → strategy health → input drift → proposals. Runs 18:40 IST on trading days."""

from __future__ import annotations

from datetime import date
from typing import Any

from app.core.calendar import TradingCalendar
from app.core.clock import get_clock, to_ist
from app.core.logging import get_logger
from app.db.session import new_session
from app.learning import calibration, drift, outcomes, proposals

log = get_logger("jobs.learning")


def run(day: date | None = None) -> dict[str, Any]:
    day = day or to_ist(get_clock().now()).date()
    with new_session() as db:
        out: dict[str, Any] = {"outcomes": outcomes.evaluate(db, day)}
        db.commit()
        out["calibration"] = calibration.run(db, day)
        db.commit()
        out["health"] = {h.strategy_id: h.status for h in drift.strategy_health(db, day)}
        db.commit()
        out["input_drift"] = drift.input_drift(db, day)
        out["proposals"] = proposals.run(db, day)
        db.commit()
    log.info("learning.run", outcomes=out["outcomes"], calibration=out["calibration"])
    return out


def scheduled(cal: TradingCalendar) -> None:
    today = to_ist(get_clock().now()).date()
    if cal.covers(today) and not cal.is_trading_day(today):
        return
    run(today)
