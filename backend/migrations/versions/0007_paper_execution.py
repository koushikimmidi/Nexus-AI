"""Phase 7: paper account, equity snapshots, signals, order intents, orders, order events (append-only), fills,
positions, journal, alerts, kill-switch events (append-only).

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def _append_only(t: str) -> None:
    op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {t} "
               "FOR EACH STATEMENT EXECUTE FUNCTION nexus_forbid_mutation();")


def upgrade() -> None:
    op.create_table(
        "paper_accounts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(32), nullable=False, unique=True),
        sa.Column("starting_capital", sa.Float(53), nullable=False),
        sa.Column("cash", sa.Float(53), nullable=False),
        sa.Column("unsettled_cash", sa.Float(53), nullable=False, server_default="0"),
        sa.Column("equity_peak", sa.Float(53), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_processed_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "equity_snapshots",
        sa.Column("account_id", sa.Integer, primary_key=True),
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("cash", sa.Float(53), nullable=False),
        sa.Column("positions_value", sa.Float(53), nullable=False),
        sa.Column("equity", sa.Float(53), nullable=False),
        sa.Column("realized_pnl", sa.Float(53), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "signals",
        sa.Column("signal_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("signal_date", sa.Date, nullable=False),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("strategy_id", sa.String(64), nullable=False),
        sa.Column("strategy_version", sa.String(16), nullable=False),
        sa.Column("plan", JSONB, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),  # proposed | risk_rejected | ordered | expired
        sa.Column("decision_id", UUID(as_uuid=True)),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.UniqueConstraint("signal_date", "instrument_token", "strategy_id", "action", name="uq_signal_once"),
    )
    op.create_table(
        "order_intents",
        sa.Column("intent_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("decision_id", UUID(as_uuid=True), nullable=False, unique=True),  # idempotency: one order/decision
        sa.Column("tag", sa.String(20), nullable=False, unique=True),
        sa.Column("signal_id", UUID(as_uuid=True)),
        sa.Column("account_id", sa.Integer, nullable=False),
        sa.Column("broker", sa.String(16), nullable=False),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.Column("order_type", sa.String(8), nullable=False),
        sa.Column("limit_price", sa.Float(53)),
        sa.Column("trigger_price", sa.Float(53)),
        sa.Column("stop", sa.Float(53)),
        sa.Column("target", sa.Float(53)),
        sa.Column("strategy_id", sa.String(64)),
        sa.Column("valid_for_date", sa.Date, nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("filled_qty", sa.Integer, nullable=False, server_default="0"),
        sa.Column("avg_price", sa.Float(53)),
        sa.Column("reason", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_intents_state", "order_intents", ["account_id", "state"])
    op.create_table(
        "order_events",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("intent_id", UUID(as_uuid=True), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("from_state", sa.String(16)),
        sa.Column("to_state", sa.String(16), nullable=False),
        sa.Column("detail", JSONB),
    )
    op.create_index("ix_order_events_intent", "order_events", ["intent_id"])
    _append_only("order_events")
    op.create_table(
        "fills",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("intent_id", UUID(as_uuid=True), nullable=False),
        sa.Column("account_id", sa.Integer, nullable=False),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.Column("price", sa.Float(53), nullable=False),
        sa.Column("charges", sa.Float(53), nullable=False),
        sa.Column("charges_detail", JSONB, nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bar_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fill_model", sa.String(32), nullable=False),
    )
    _append_only("fills")
    op.create_table(
        "paper_positions",
        sa.Column("account_id", sa.Integer, primary_key=True),
        sa.Column("instrument_token", sa.BigInteger, primary_key=True),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.Column("avg_price", sa.Float(53), nullable=False),
        sa.Column("stop", sa.Float(53)),
        sa.Column("initial_stop", sa.Float(53)),
        sa.Column("target", sa.Float(53)),
        sa.Column("strategy_id", sa.String(64)),
        sa.Column("signal_id", UUID(as_uuid=True)),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bars_held", sa.Integer, nullable=False, server_default="0"),
        sa.Column("high_watermark", sa.Float(53), nullable=False),
        sa.Column("low_watermark", sa.Float(53), nullable=False),
        sa.Column("entry_charges", sa.Float(53), nullable=False),
        sa.Column("last_price", sa.Float(53)),
        sa.Column("pending_exit", sa.String(32)),
    )
    op.create_table(
        "journal_entries",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("account_id", sa.Integer, nullable=False),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("strategy_id", sa.String(64)),
        sa.Column("signal_id", UUID(as_uuid=True)),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.Column("entry_price", sa.Float(53), nullable=False),
        sa.Column("exit_price", sa.Float(53), nullable=False),
        sa.Column("initial_stop", sa.Float(53)),
        sa.Column("exit_reason", sa.String(32), nullable=False),
        sa.Column("gross_pnl", sa.Float(53), nullable=False),
        sa.Column("charges", sa.Float(53), nullable=False),
        sa.Column("net_pnl", sa.Float(53), nullable=False),
        sa.Column("r_multiple", sa.Float(53)),
        sa.Column("mae_r", sa.Float(53)),
        sa.Column("mfe_r", sa.Float(53)),
        sa.Column("bars_held", sa.Integer, nullable=False),
        sa.Column("context", JSONB),
    )
    op.create_table(
        "alerts",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("priority", sa.String(8), nullable=False),
        sa.Column("dedup_key", sa.String(128), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),  # queued | sent | failed | suppressed | not_configured
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.Text),
    )
    op.create_index("ix_alerts_status", "alerts", ["status", "created_at"])
    op.create_table(
        "kill_switch_events",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action", sa.String(8), nullable=False),  # ENGAGE | REARM
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("policy", sa.String(16)),
        sa.Column("reason", sa.Text),
    )
    _append_only("kill_switch_events")


def downgrade() -> None:
    for t in ("kill_switch_events", "order_events", "fills"):
        op.execute(f"DROP TRIGGER IF EXISTS {t}_append_only ON {t};")
    for t in ("kill_switch_events", "alerts", "journal_entries", "paper_positions", "fills", "order_events",
              "order_intents", "signals", "equity_snapshots", "paper_accounts"):
        op.drop_table(t)
