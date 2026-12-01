"""One broker interface for paper and live (spec §6): the identical decision → risk → execution path runs in both.

Implementations: ``app.brokers.paper.PaperBroker`` (simulated) and ``app.brokers.zerodha.ZerodhaBroker`` (live,
Phase 15; reachable only in ASSISTED mode after the live gates, see ``app.live.gates``).
"""

from __future__ import annotations

from typing import Protocol

from sqlalchemy.orm import Session

from app.db.models import OrderIntent


class BrokerInterface(Protocol):
    name: str

    def submit(self, db: Session, intent: OrderIntent) -> None:
        """Accept an order (state → OPEN), reject it (→ REJECTED) or, live only, record an ambiguous outcome
        (→ UNKNOWN, resolved later by querying the order book by tag). Must be idempotent per intent."""

    def cancel(self, db: Session, intent: OrderIntent, reason: str) -> None:
        """Cancel an order. Paper: immediate. Live: a request; the order-book sync confirms CANCELLED."""
