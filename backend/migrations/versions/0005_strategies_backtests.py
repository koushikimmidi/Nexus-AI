"""Phase 5: strategies, versions, state history, backtests, backtest trades.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "strategy_versions",
        sa.Column("strategy_id", sa.String(64), primary_key=True),
        sa.Column("version", sa.String(16), primary_key=True),
        sa.Column("spec", JSONB, nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "strategy_states",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("strategy_id", sa.String(64), nullable=False),
        sa.Column("version", sa.String(16), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changed_by", sa.String(64), nullable=False),
        sa.Column("evidence", JSONB),
    )
    op.execute("CREATE TRIGGER strategy_states_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON strategy_states "
               "FOR EACH STATEMENT EXECUTE FUNCTION nexus_forbid_mutation();")
    op.create_table(
        "backtests",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("parent_id", UUID(as_uuid=True)),
        sa.Column("kind", sa.String(16), nullable=False),  # single | is | oos | walk_forward | wf_window
        sa.Column("strategy_id", sa.String(64), nullable=False),
        sa.Column("strategy_version", sa.String(16), nullable=False),
        sa.Column("params", JSONB, nullable=False),
        sa.Column("config", JSONB, nullable=False),
        sa.Column("universe", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),  # queued | running | done | failed
        sa.Column("metrics", JSONB),
        sa.Column("bias_flags", JSONB),
        sa.Column("skipped", JSONB),
        sa.Column("equity", JSONB),
        sa.Column("data_hash", sa.String(64)),
        sa.Column("result_hash", sa.String(64)),
        sa.Column("code_commit", sa.String(64), nullable=False),
        sa.Column("engine_version", sa.String(16)),
        sa.Column("seed", sa.Integer, nullable=False),
        sa.Column("error", sa.Text),
        sa.Column("requested_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_backtests_strategy", "backtests", ["strategy_id", "created_at"])
    op.create_table(
        "backtest_trades",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("backtest_id", UUID(as_uuid=True), nullable=False),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("entry_date", sa.Date, nullable=False),
        sa.Column("entry_price", sa.Float(53), nullable=False),
        sa.Column("exit_date", sa.Date, nullable=False),
        sa.Column("exit_price", sa.Float(53), nullable=False),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.Column("initial_stop", sa.Float(53), nullable=False),
        sa.Column("target", sa.Float(53)),
        sa.Column("exit_reason", sa.String(32), nullable=False),
        sa.Column("gross_pnl", sa.Float(53), nullable=False),
        sa.Column("charges", sa.Float(53), nullable=False),
        sa.Column("net_pnl", sa.Float(53), nullable=False),
        sa.Column("r_multiple", sa.Float(53), nullable=False),
        sa.Column("mae_r", sa.Float(53), nullable=False),
        sa.Column("mfe_r", sa.Float(53), nullable=False),
        sa.Column("bars_held", sa.Integer, nullable=False),
    )
    op.create_index("ix_bt_trades_bt", "backtest_trades", ["backtest_id"])


def downgrade() -> None:
    op.drop_table("backtest_trades")
    op.drop_table("backtests")
    op.execute("DROP TRIGGER IF EXISTS strategy_states_append_only ON strategy_states;")
    op.drop_table("strategy_states")
    op.drop_table("strategy_versions")
