"""Append-only, hash-chained audit log (spec §14, §41.13).

Each row's ``hash`` = SHA-256(prev_hash + canonical JSON of the row's content). Rewriting or deleting any row
breaks every later hash, which ``verify_chain`` detects. The database trigger blocks UPDATE/DELETE outright.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.db.models import AuditLog

GENESIS = "0" * 64
_LOCK_ID = 7_301_001  # pg advisory lock serialising appends


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def compute_hash(prev_hash: str, content: dict[str, Any]) -> str:
    return hashlib.sha256((prev_hash + canonical(content)).encode()).hexdigest()


def _content(
    ts: datetime,
    actor: str,
    action: str,
    entity: str,
    entity_id: str | None,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    mode: str,
) -> dict[str, Any]:
    return {
        "ts": ts.astimezone(UTC).isoformat(),  # normalised: DB session timezone must not change the hash
        "actor": actor,
        "action": action,
        "entity": entity,
        "entity_id": entity_id,
        "before": before,
        "after": after,
        "mode": mode,
    }


def append(
    session: Session,
    *,
    actor: str,
    action: str,
    entity: str,
    mode: str,
    entity_id: str | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditLog:
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_ID})
    prev = session.scalar(select(AuditLog.hash).order_by(AuditLog.id.desc()).limit(1)) or GENESIS
    ts = get_clock().now()
    content = _content(ts, actor, action, entity, entity_id, before, after, mode)
    row = AuditLog(
        ts=ts,
        actor=actor,
        action=action,
        entity=entity,
        entity_id=entity_id,
        before=before,
        after=after,
        mode=mode,
        prev_hash=prev,
        hash=compute_hash(prev, content),
    )
    session.add(row)
    session.flush()
    return row


def verify_chain(rows: Iterable[AuditLog]) -> int | None:
    """Return the id of the first row whose link or hash is wrong, or ``None`` if the chain is intact."""
    prev = GENESIS
    for r in rows:
        content = _content(r.ts, r.actor, r.action, r.entity, r.entity_id, r.before, r.after, r.mode)
        if r.prev_hash != prev or r.hash != compute_hash(prev, content):
            return r.id
        prev = r.hash
    return None
