"""Prometheus-format metrics (spec §35 monitoring) for an external uptime/metrics scraper.

Off by default: the endpoint answers 404 until ``NEXUS_METRICS_TOKEN`` is set, then requires
``Authorization: Bearer <token>``. It exposes health states and counters only: no prices, positions, P&L or secrets.
"""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select

from app import __version__
from app.api.deps import CalendarDep, DbDep, RedisDep, SettingsDep
from app.api.system import age_hours, collect_health, read_json
from app.core.clock import get_clock
from app.db.models import Alert

router = APIRouter(tags=["system"])

STATUS_VALUE = {"ok": 1.0, "degraded": 0.5, "down": 0.0}


def _esc(v: str) -> str:
    return v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


Sample = tuple[dict[str, str], float]
Metric = tuple[str, str, str, list[Sample]]


def render(lines: list[Metric]) -> str:
    out: list[str] = []
    for name, kind, help_, samples in lines:
        out += [f"# HELP {name} {help_}", f"# TYPE {name} {kind}"]
        for labels, value in samples:
            lab = ",".join(f'{k}="{_esc(v)}"' for k, v in labels.items())
            out.append(f"{name}{{{lab}}} {value:g}" if lab else f"{name} {value:g}")
    return "\n".join(out) + "\n"


@router.get("/metrics", response_class=PlainTextResponse, include_in_schema=False)
def metrics(
    db: DbDep, r: RedisDep, cal: CalendarDep, settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
) -> PlainTextResponse:
    token = settings.metrics_token.get_secret_value()
    if not token:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    given = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad metrics token")

    from app.agents.llm import spent_today

    now = get_clock().now()
    report = collect_health(db, r, cal, settings)
    built = [c for c in report.components if c.status != "not_configured"]
    queued = db.scalar(select(func.count()).select_from(Alert).where(Alert.status == "queued")) or 0
    backup = read_json(settings.backups_dir / "last_backup.json")
    drill = read_json(settings.backups_dir / "last_restore_drill.json")
    lines: list[Metric] = [
        ("nexus_build_info", "gauge", "Build version", [({"version": __version__}, 1.0)]),
        ("nexus_mode", "gauge", "Operating mode (1 for the active one)",
         [({"mode": m}, float(report.mode.value == m)) for m in ("PAPER", "ASSISTED", "AUTO")]),
        ("nexus_up", "gauge", "Overall health: 1 ok, 0.5 degraded, 0 down", [({}, STATUS_VALUE[report.overall])]),
        ("nexus_component_status", "gauge", "Component health: 1 ok, 0.5 degraded, 0 down",
         [({"component": c.name}, STATUS_VALUE[c.status]) for c in built]),
        ("nexus_component_configured", "gauge", "1 if the component is configured",
         [({"component": c.name}, float(c.status != "not_configured")) for c in report.components]),
        ("nexus_alerts_queued", "gauge", "Alerts waiting to be sent", [({}, float(queued))]),
        ("nexus_llm_spend_inr_today", "gauge", "Claude spend today in INR",
         [({}, float(spent_today(db)) if settings.llm_configured else 0.0)]),
    ]
    if backup is not None:
        lines.append(("nexus_backup_age_hours", "gauge", "Hours since the last backup attempt",
                      [({"ok": str(bool(backup.get("ok"))).lower()}, round(age_hours(now, backup["at"]), 2))]))
    if drill is not None:
        lines.append(("nexus_restore_drill_age_hours", "gauge", "Hours since the last restore drill",
                      [({"ok": str(bool(drill.get("ok"))).lower()}, round(age_hours(now, drill["at"]), 2))]))
    return PlainTextResponse(render(lines), media_type="text/plain; version=0.0.4")
