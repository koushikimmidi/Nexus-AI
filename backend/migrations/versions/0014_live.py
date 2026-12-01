"""Phase 15: assisted live execution — approvals, live positions/fills/trades, reconciliation, acknowledgements.

``reconciliation_runs``, ``live_fills``, ``live_trades``, ``live_equity_snapshots`` and ``live_acknowledgements`` are
append-only (each is a dated record). ``approvals`` change status only through an authenticated decision or expiry;
``live_positions`` is NEXUS's own view of the positions it opened (reconciled against Zerodha holdings).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

APPEND_ONLY = ["reconciliation_runs", "live_fills", "live_trades", "live_acknowledgements"]


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.add_column("order_intents", sa.Column("broker_order_id", sa.String(32), nullable=True))
    op.create_index("ix_order_intents_broker_order_id", "order_intents", ["broker_order_id"])

    op.create_table(
        "approvals",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        _ts("created_at"),
        _ts("active_from"),
        _ts("expires_at"),
        sa.Column("kind", sa.String(8), nullable=False),  # entry / exit
        sa.Column("status", sa.String(12), nullable=False),  # pending/approved/rejected/expired/failed
        sa.Column("signal_id", UUID(as_uuid=True)),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("strategy_id", sa.String(64)),
        sa.Column("limit_price", sa.Float(53), nullable=False),
        sa.Column("stop", sa.Float(53)),
        sa.Column("target", sa.Float(53)),
        sa.Column("zone_low", sa.Float(53)),
        sa.Column("zone_high", sa.Float(53)),
        sa.Column("qty_preview", sa.Integer),
        sa.Column("card", JSONB, nullable=False),
        _ts("decided_at", nullable=True),
        sa.Column("decided_by", sa.String(64)),
        sa.Column("note", sa.Text),
        sa.Column("decision_id", UUID(as_uuid=True)),
        sa.Column("intent_id", UUID(as_uuid=True)),
    )
    op.create_index("ix_approvals_status", "approvals", ["status", "expires_at"])

    op.create_table(
        "live_positions",
        sa.Column("instrument_token", sa.BigInteger, primary_key=True),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.Column("avg_price", sa.Float(53), nullable=False),
        sa.Column("stop", sa.Float(53)),
        sa.Column("initial_stop", sa.Float(53)),
        sa.Column("target", sa.Float(53)),
        sa.Column("strategy_id", sa.String(64)),
        sa.Column("signal_id", UUID(as_uuid=True)),
        _ts("opened_at"),
        sa.Column("entry_charges", sa.Float(53), nullable=False, server_default="0"),
        sa.Column("gtt_trigger_id", sa.BigInteger),
        sa.Column("gtt_qty", sa.Integer),
        sa.Column("gtt_stop", sa.Float(53)),
        sa.Column("gtt_target", sa.Float(53)),
        sa.Column("pending_exit", sa.String(32)),
        sa.Column("bars_held", sa.Integer, nullable=False, server_default="0"),
        sa.Column("high_watermark", sa.Float(53)),
        sa.Column("low_watermark", sa.Float(53)),
        sa.Column("last_price", sa.Float(53)),
        _ts("updated_at"),
    )

    op.create_table(
        "live_fills",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("trade_id", sa.String(32), nullable=False, unique=True),
        sa.Column("broker_order_id", sa.String(32), nullable=False),
        sa.Column("intent_id", UUID(as_uuid=True)),  # null for GTT-triggered exits (placed by Zerodha)
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.Column("price", sa.Float(53), nullable=False),
        sa.Column("charges", sa.Float(53), nullable=False),
        sa.Column("source", sa.String(8), nullable=False),  # intent / gtt
        _ts("ts"),
    )

    op.create_table(
        "live_trades",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("strategy_id", sa.String(64)),
        sa.Column("signal_id", UUID(as_uuid=True)),
        _ts("opened_at"),
        _ts("closed_at"),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.Column("entry_price", sa.Float(53), nullable=False),
        sa.Column("exit_price", sa.Float(53), nullable=False),
        sa.Column("initial_stop", sa.Float(53)),
        sa.Column("exit_reason", sa.String(32), nullable=False),
        sa.Column("gross_pnl", sa.Float(53), nullable=False),
        sa.Column("charges", sa.Float(53), nullable=False),
        sa.Column("net_pnl", sa.Float(53), nullable=False),
        sa.Column("r_multiple", sa.Float(53)),
    )

    op.create_table(
        "live_equity_snapshots",
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("equity", sa.Float(53), nullable=False),
        sa.Column("realized", sa.Float(53), nullable=False),
        sa.Column("unrealized", sa.Float(53), nullable=False),
        sa.Column("cap", sa.Float(53), nullable=False),
        _ts("taken_at"),
    )

    op.create_table(
        "reconciliation_runs",
        sa.Column("id", sa.BigInteger, primary_key=True),
        _ts("ts"),
        sa.Column("ok", sa.Boolean, nullable=False),
        sa.Column("issues", JSONB, nullable=False),
        sa.Column("summary", JSONB, nullable=False),
    )
    op.create_index("ix_reconciliation_runs_ts", "reconciliation_runs", ["ts"])

    op.create_table(
        "live_acknowledgements",
        sa.Column("id", sa.BigInteger, primary_key=True),
        _ts("ts"),
        sa.Column("kind", sa.String(24), nullable=False),  # static_ip / compliance_review
        sa.Column("value", sa.String(128), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
    )

    for t in APPEND_ONLY:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {t} "
                   "FOR EACH STATEMENT EXECUTE FUNCTION nexus_forbid_mutation();")


def downgrade() -> None:
    for t in ["live_acknowledgements", "reconciliation_runs", "live_equity_snapshots", "live_trades", "live_fills",
              "live_positions", "approvals"]:
        op.drop_table(t)
    op.drop_index("ix_order_intents_broker_order_id", "order_intents")
    op.drop_column("order_intents", "broker_order_id")
