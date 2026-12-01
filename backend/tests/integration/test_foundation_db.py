"""Integration tests against a real Postgres/TimescaleDB.

Set NEXUS_TEST_ADMIN_DATABASE_URL to a superuser URL (e.g. the compose `db` service). Each run creates a throwaway
database named ``nexus_test_<random>``, migrates it, and drops it afterwards.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_calendar
from app.audit import log as audit
from app.core.calendar import TradingCalendar
from app.core.config import get_settings
from app.core.mode import Mode, ModeChangeRefused, change_mode, current_mode
from app.core.security import encrypt, hash_password, new_totp_secret
from app.db.calendar_sync import sync_calendar
from app.db.models import AuditLog, User
from app.db.session import get_session
from tests.integration.conftest import FIXTURES

pytestmark = pytest.mark.integration


def test_extensions_and_hypertable(db: Session) -> None:
    exts = set(db.scalars(text("SELECT extname FROM pg_extension")).all())
    assert {"timescaledb", "vector"} <= exts
    ht = db.scalar(text(
        "SELECT count(*) FROM timescaledb_information.hypertables WHERE hypertable_name='system_health'"
    ))
    assert ht == 1


def test_audit_chain_and_append_only(db: Session) -> None:
    for i in range(3):
        audit.append(db, actor="t", action="a", entity="e", entity_id=str(i), mode="PAPER", after={"i": i})
    db.commit()
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    assert audit.verify_chain(rows) is None
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("UPDATE audit_log SET actor='evil'"))
    db.rollback()
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text("DELETE FROM audit_log"))
    db.rollback()


def test_mode_defaults_to_paper_and_live_is_refused(db: Session) -> None:
    assert current_mode(db) is Mode.PAPER
    with pytest.raises(ModeChangeRefused):
        change_mode(db, Mode.AUTO, actor="t", reason="testing refusal")
    db.commit()
    assert current_mode(db) is Mode.PAPER
    last = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(1)).one()
    assert last.action == "mode_change_refused"


def test_calendar_sync_is_idempotent(db: Session) -> None:
    assert sync_calendar(db, FIXTURES) == 365
    assert sync_calendar(db, FIXTURES) == 365
    db.commit()
    n = db.scalar(text("SELECT count(*) FROM trading_calendar WHERE date >= '2031-01-01' AND date < '2032-01-01'"))
    assert n == 365


def test_login_flow_and_lockout(engine: Engine) -> None:
    from app.main import create_app

    key = get_settings().secret_key.get_secret_value()
    secret = new_totp_secret()
    maker = sessionmaker(bind=engine)
    with maker() as s:
        s.add(User(username=f"u{uuid.uuid4().hex[:6]}", password_hash=hash_password("a-very-long-password"),
                   totp_secret_enc=encrypt(key, secret, "totp")))
        s.commit()
        username = s.scalars(select(User.username).order_by(User.id.desc())).first()

    def _session() -> Iterator[Session]:
        s = maker()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    app = create_app()
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_calendar] = lambda: TradingCalendar.load_dir(FIXTURES)
    client = TestClient(app, headers={"x-nexus-request": "1"})

    code = pyotp.TOTP(secret).at(datetime.now(UTC))
    bad = client.post("/api/auth/login", json={"username": username, "password": "wrong-password!", "totp": code})
    assert bad.status_code == 401
    ok = client.post("/api/auth/login", json={"username": username, "password": "a-very-long-password", "totp": code})
    assert ok.status_code == 200, ok.text
    assert client.get("/api/auth/me").json()["username"] == username
    refused = client.post("/api/system/mode", json={"mode": "AUTO", "reason": "should fail", "totp": code,
                                                   "confirm": "I UNDERSTAND"})
    assert refused.status_code == 409
    assert client.get("/api/system/mode").json()["mode"] == "PAPER"
