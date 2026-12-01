"""Health watchdog (spec §35): every few minutes the worker runs all health checks and raises an alert when a component
has been down for ``watchdog_down_checks`` consecutive checks, and once more when it recovers.

State lives in Redis (``nexus:watchdog``: component → consecutive down count, "alerted" flag), so a worker restart does
not re-alert for a component already reported. Alerts go through the normal queue (stored, de-duplicated, Telegram if
configured). The watchdog cannot report its own worker dying: that is covered by Docker restarts and by an external
scraper of /api/metrics (nexus_component_status{component="worker"}), see docs/RUNBOOKS/monitoring.md.
"""

from __future__ import annotations

import json

from redis import Redis
from sqlalchemy.orm import Session

from app.core.calendar import TradingCalendar
from app.core.config import Settings
from app.notifications import alerts
from app.schemas.system import HealthReport

STATE_KEY = "nexus:watchdog"
SKIP = {"worker"}  # the watchdog runs inside the worker; its own liveness is watched from outside


def evaluate(db: Session, r: Redis, report: HealthReport, threshold: int) -> list[str]:
    """Update the per-component state and enqueue alerts; returns the alert texts raised."""
    raised: list[str] = []
    for c in report.components:
        if c.name in SKIP or c.status == "not_configured":
            continue
        raw = r.hget(STATE_KEY, c.name)
        st = json.loads(raw) if raw else {"down": 0, "alerted": False}
        if c.status == "down":
            st["down"] += 1
            if st["down"] >= threshold and not st["alerted"]:
                text = f"⚠️ {c.name} is DOWN ({st['down']} checks in a row)\n{c.detail}"
                alerts.enqueue(db, "health", text, priority="high", dedup_key=f"watchdog:{c.name}:down",
                               window_minutes=360)
                st["alerted"] = True
                raised.append(text)
        else:
            if st["alerted"]:
                text = f"✅ {c.name} recovered ({c.status})\n{c.detail}"
                alerts.enqueue(db, "health", text, dedup_key=f"watchdog:{c.name}:up:{c.checked_at:%Y%m%d%H%M}")
                raised.append(text)
            st = {"down": 0, "alerted": False}
        r.hset(STATE_KEY, c.name, json.dumps(st))
    db.commit()
    return raised


def run(db: Session, r: Redis, cal: TradingCalendar, settings: Settings) -> list[str]:
    from app.api.system import collect_health

    return evaluate(db, r, collect_health(db, r, cal, settings), settings.watchdog_down_checks)
