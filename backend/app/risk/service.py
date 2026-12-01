"""Evaluate → sign → persist. The only way a RiskDecision comes into existence. No AI imports."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.clock import get_clock
from app.core.config import get_settings
from app.db.models import RiskDecisionRecord
from app.risk import config as rcfg
from app.risk.engine import OrderRequest, PortfolioState, evaluate
from app.risk.signing import build_record, signing_key


def key() -> bytes:
    s = get_settings()
    return signing_key(s.secret_key.get_secret_value(), s.risk_signing_key.get_secret_value())


def decide(db: Session, req: OrderRequest, pf: PortfolioState, source: str) -> dict[str, Any]:
    version, cfg = rcfg.active(db)
    dec = evaluate(req, pf, cfg)
    now = get_clock().now()
    record = build_record(req, dec, version, now, cfg.decision_ttl_seconds, key())
    db.add(RiskDecisionRecord(
        decision_id=uuid.UUID(record["decision_id"]), created_at=now,
        expires_at=datetime.fromisoformat(record["expires_at"]), instrument_token=req.instrument_token,
        symbol=req.symbol, action=req.action, mode=req.mode, approved=dec.approved, approved_qty=dec.approved_qty,
        risk_config_version=version, engine_version=dec.engine_version, record=record,
        signature=record["signature"], source=source,
    ))
    return record
