"""Signed, expiring RiskDecisions (spec §24: "every order request must receive a signed RiskDecision").

The signature is HMAC-SHA256 over the canonical JSON of the decision's essential fields. Execution (Phase 7) must
call ``verify`` and refuse anything unsigned, tampered with, or expired. The signing key is ``NEXUS_RISK_SIGNING_KEY``
if set, otherwise derived from ``NEXUS_SECRET_KEY`` with a dedicated purpose label.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any

from app.risk.engine import Decision, OrderRequest

SIGNED_FIELDS = ("decision_id", "created_at", "expires_at", "request", "approved", "approved_qty",
                 "risk_config_version", "engine_version")


class InvalidDecision(Exception):
    pass


def signing_key(secret_key: str, explicit: str = "") -> bytes:
    if explicit:
        return explicit.encode()
    return hashlib.sha256(f"risk-decision:{secret_key}".encode()).digest()


def _canonical(payload: dict[str, Any]) -> bytes:
    return json.dumps({k: payload[k] for k in SIGNED_FIELDS}, sort_keys=True, separators=(",", ":"),
                      default=str).encode()


def sign(key: bytes, payload: dict[str, Any]) -> str:
    return hmac.new(key, _canonical(payload), hashlib.sha256).hexdigest()


def build_record(req: OrderRequest, dec: Decision, config_version: int, now: datetime, ttl_seconds: int,
                 key: bytes) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "decision_id": str(uuid.uuid4()),
        "created_at": now.isoformat(),
        "expires_at": (now + timedelta(seconds=ttl_seconds)).isoformat(),
        "request": req.model_dump(mode="json"),
        "approved": dec.approved,
        "approved_qty": dec.approved_qty,
        "risk_config_version": config_version,
        "engine_version": dec.engine_version,
        "rules": [asdict(x) for x in dec.rules],
        "sizing": dec.sizing,
        "multiplier": dec.multiplier,
        "downgrade_to_paper": dec.downgrade_to_paper,
        "reasons": dec.reasons,
    }
    payload["signature"] = sign(key, payload)
    return payload


def verify(key: bytes, record: dict[str, Any], now: datetime) -> None:
    """Raise ``InvalidDecision`` unless the record is genuine, approved, and not expired."""
    sig = record.get("signature")
    if not isinstance(sig, str) or not all(k in record for k in SIGNED_FIELDS):
        raise InvalidDecision("unsigned or incomplete decision")
    if not hmac.compare_digest(sig, sign(key, record)):
        raise InvalidDecision("signature mismatch (decision was altered or signed with another key)")
    if not record["approved"] or record["approved_qty"] <= 0:
        raise InvalidDecision("decision is a rejection")
    if now >= datetime.fromisoformat(record["expires_at"]):
        raise InvalidDecision("decision expired")
