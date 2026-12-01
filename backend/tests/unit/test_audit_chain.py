from datetime import UTC, datetime, timedelta, timezone

from app.audit.log import GENESIS, _content, compute_hash, verify_chain
from app.db.models import AuditLog


def _chain(n: int) -> list[AuditLog]:
    rows: list[AuditLog] = []
    prev = GENESIS
    for i in range(n):
        ts = datetime(2026, 11, 26, tzinfo=UTC) + timedelta(seconds=i)
        c = _content(ts, "tester", "act", "thing", str(i), None, {"i": i}, "PAPER")
        r = AuditLog(
            id=i + 1, ts=ts, actor="tester", action="act", entity="thing", entity_id=str(i),
            before=None, after={"i": i}, mode="PAPER", prev_hash=prev, hash=compute_hash(prev, c),
        )
        rows.append(r)
        prev = r.hash
    return rows


def test_intact_chain_verifies() -> None:
    assert verify_chain(_chain(5)) is None


def test_tampered_row_detected() -> None:
    rows = _chain(5)
    rows[2].after = {"i": 999}
    assert verify_chain(rows) == 3


def test_deleted_row_detected() -> None:
    rows = _chain(5)
    del rows[1]
    assert verify_chain(rows) == 3


def test_hash_independent_of_timezone_representation() -> None:
    rows = _chain(2)
    rows[0].ts = rows[0].ts.astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert verify_chain(rows) is None
