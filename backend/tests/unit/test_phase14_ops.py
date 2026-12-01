"""Phase 14: backup health, Prometheus rendering, metrics auth, health watchdog (no DB needed)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_calendar
from app.api.metrics import render
from app.api.system import check_backups
from app.core.calendar import TradingCalendar
from app.core.config import Settings, get_settings
from app.main import create_app
from app.monitoring import watchdog
from app.schemas.system import ComponentHealth, HealthReport

NOW = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


def _settings(tmp: Path, **kw: Any) -> Settings:
    return Settings(secret_key="x" * 40, backups_dir=tmp, **kw)  # type: ignore[arg-type]


def _write(tmp: Path, name: str, **data: Any) -> None:
    (tmp / name).write_text(json.dumps(data), encoding="utf-8")


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_backups_missing_is_degraded(tmp_path: Path) -> None:
    st, detail = check_backups(_settings(tmp_path), NOW)
    assert st == "degraded" and "no backup yet" in detail


def test_backups_fresh_with_drill_ok(tmp_path: Path) -> None:
    _write(tmp_path, "last_backup.json", ok=True, at=_iso(NOW - timedelta(hours=6)), bytes=2_000_000)
    _write(tmp_path, "last_restore_drill.json", ok=True, at=_iso(NOW - timedelta(days=2)))
    st, detail = check_backups(_settings(tmp_path), NOW)
    assert st == "ok", detail
    assert "6h ago" in detail and "2.0 MB" in detail and "passed 2d ago" in detail


def test_backups_without_drill_is_degraded(tmp_path: Path) -> None:
    _write(tmp_path, "last_backup.json", ok=True, at=_iso(NOW - timedelta(hours=1)), bytes=1)
    assert check_backups(_settings(tmp_path), NOW)[0] == "degraded"


@pytest.mark.parametrize(("backup", "drill", "expected"), [
    ({"ok": True, "hours": 40}, {"ok": True, "days": 1}, "down"),     # stale backup
    ({"ok": False, "hours": 1}, {"ok": True, "days": 1}, "down"),     # failed backup
    ({"ok": True, "hours": 1}, {"ok": False, "days": 1}, "degraded"),  # failed drill
    ({"ok": True, "hours": 1}, {"ok": True, "days": 40}, "degraded"),  # stale drill
])
def test_backup_states(tmp_path: Path, backup: dict[str, Any], drill: dict[str, Any], expected: str) -> None:
    _write(tmp_path, "last_backup.json", ok=backup["ok"], at=_iso(NOW - timedelta(hours=backup["hours"])), bytes=1,
           message="pg_dump failed")
    _write(tmp_path, "last_restore_drill.json", ok=drill["ok"], at=_iso(NOW - timedelta(days=drill["days"])))
    assert check_backups(_settings(tmp_path), NOW)[0] == expected


def test_backup_json_garbage_is_treated_as_missing(tmp_path: Path) -> None:
    (tmp_path / "last_backup.json").write_text("{not json", encoding="utf-8")
    assert "no backup yet" in check_backups(_settings(tmp_path), NOW)[1]


def test_prometheus_render_escapes_labels() -> None:
    out = render([("nexus_x", "gauge", "help text", [({"component": 'a"b\nc'}, 0.5), ({}, 1)])])
    assert out.splitlines() == [
        "# HELP nexus_x help text", "# TYPE nexus_x gauge", 'nexus_x{component="a\\"b c"} 0.5', "nexus_x 1"]


def _client(settings: Settings) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_calendar] = lambda: TradingCalendar.load_dir(Path("does-not-exist"))
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_metrics_off_without_token(tmp_path: Path) -> None:
    assert _client(_settings(tmp_path)).get("/api/metrics").status_code == 404


def test_metrics_rejects_bad_token(tmp_path: Path) -> None:
    c = _client(_settings(tmp_path, metrics_token="s3cret-token"))
    assert c.get("/api/metrics").status_code == 401
    assert c.get("/api/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401


def _report(**statuses: str) -> HealthReport:
    return HealthReport(overall="ok", mode="PAPER", components=[  # type: ignore[arg-type]
        ComponentHealth(name=n, status=s, checked_at=NOW, detail=f"{n} detail")  # type: ignore[arg-type]
        for n, s in statuses.items()])


def test_watchdog_alerts_once_after_threshold_then_on_recovery(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(watchdog.alerts, "enqueue",
                        lambda db, kind, text, **kw: sent.append((kind, text)))
    r = fakeredis.FakeRedis()
    db = MagicMock()
    down = _report(redis="down", worker="down", llm="not_configured", database="ok")
    assert watchdog.evaluate(db, r, down, threshold=2) == []          # first strike: no alert
    first = watchdog.evaluate(db, r, down, threshold=2)               # second: alert
    assert len(first) == 1 and "redis is DOWN (2 checks in a row)" in first[0]
    assert watchdog.evaluate(db, r, down, threshold=2) == []          # still down: no repeat
    rec = watchdog.evaluate(db, r, _report(redis="degraded", worker="down", database="ok"), threshold=2)
    assert len(rec) == 1 and "redis recovered (degraded)" in rec[0]
    assert [k for k, _ in sent] == ["health", "health"]                # worker (self) and not_configured never alert
    assert watchdog.evaluate(db, r, _report(redis="ok"), threshold=2) == []


def test_watchdog_state_survives_restart(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(watchdog.alerts, "enqueue", lambda *a, **kw: None)
    r = fakeredis.FakeRedis()
    rep = _report(database="down")
    watchdog.evaluate(MagicMock(), r, rep, threshold=1)
    assert watchdog.evaluate(MagicMock(), r, rep, threshold=1) == []  # a new worker reads the same Redis state
