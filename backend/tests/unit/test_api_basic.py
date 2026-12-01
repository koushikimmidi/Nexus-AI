from pathlib import Path

from fastapi.testclient import TestClient

from app.api.deps import get_calendar
from app.core.calendar import TradingCalendar
from app.main import create_app


def _client() -> TestClient:
    app = create_app()
    app.dependency_overrides[get_calendar] = lambda: TradingCalendar.load_dir(Path("does-not-exist"))
    return TestClient(app)


def test_liveness() -> None:
    r = _client().get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert "x-request-id" in r.headers


def test_post_without_csrf_header_rejected() -> None:
    assert _client().post("/api/auth/logout").status_code == 403


def test_components_require_auth() -> None:
    assert _client().get("/api/health/components").status_code == 401


def test_calendar_reports_unavailable_instead_of_guessing() -> None:
    body = _client().get("/api/calendar/today").json()
    assert body["status"] == "unavailable" and body["is_trading_day"] is None
