"""Scheduled jobs: graph structure + sensitivities nightly, event studies weekly, impact assessment every 15 minutes."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.core.clock import get_clock, to_ist
from app.core.logging import get_logger
from app.db.models import MarketEvent
from app.db.session import new_session
from app.events import factors as fx
from app.events import impact
from app.events import studies as es
from app.fundamentals.jobs import universe_tokens
from app.graph.build import sync_structure

log = get_logger("jobs.events")


def nightly(day: date | None = None) -> dict[str, int]:
    day = day or to_ist(get_clock().now()).date()
    with new_session() as db:
        g = sync_structure(db)
        db.commit()
        n = fx.compute(db, universe_tokens(db, day), day)
        db.commit()
        from app.scoring import opportunity

        scored = opportunity.compute(db)
        db.commit()
    log.info("events.nightly", sensitivities=n, scored=scored, **g)
    return {"sensitivities": n, "scored": scored, **g}


def weekly_studies(day: date | None = None) -> dict[str, object]:
    day = day or to_ist(get_clock().now()).date()
    with new_session() as db:
        out = es.run(db, day)
        db.commit()
    log.info("events.studies", **{k: v for k, v in out.items() if k != "rules"})
    return out


def refresh_impacts() -> dict[str, int]:
    """Detect new events and re-run the priced-in test for events from the last 7 days."""
    with new_session() as db:
        out = impact.run(db)
        recent = db.scalars(select(MarketEvent).where(
            MarketEvent.first_published_at >= get_clock().now() - timedelta(days=7))).all()
        for ev in recent:
            impact.assess(db, ev)
        db.commit()
    out["reassessed"] = len(recent)
    log.info("events.impacts", **out)
    return out
