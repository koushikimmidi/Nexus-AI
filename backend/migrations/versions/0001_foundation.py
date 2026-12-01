"""Phase 1 foundation: extensions, users, system mode, audit log, trading calendar, system health.

Revision ID: 0001
Revises:
Create Date: 2026-11-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

APPEND_ONLY_FN = """
CREATE OR REPLACE FUNCTION nexus_forbid_mutation() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'table % is append-only (% blocked)', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;
"""


def _append_only(table: str) -> None:
    op.execute(
        f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {table} "
        f"FOR EACH STATEMENT EXECUTE FUNCTION nexus_forbid_mutation();"
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb;")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector;")
    op.execute(APPEND_ONLY_FN)

    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("username", sa.String(64), nullable=False, unique=True),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("totp_secret_enc", sa.Text, nullable=False),
        sa.Column("failed_attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("locked_until", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_login_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "system_mode_changes",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changed_by", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.CheckConstraint("mode IN ('PAPER','ASSISTED','AUTO')", name="mode_valid"),
    )
    _append_only("system_mode_changes")

    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.String(128)),
        sa.Column("before", JSONB),
        sa.Column("after", JSONB),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False, unique=True),
    )
    op.create_index("ix_audit_log_ts", "audit_log", ["ts"])
    op.create_index("ix_audit_log_entity", "audit_log", ["entity", "entity_id"])
    _append_only("audit_log")

    op.create_table(
        "trading_calendar",
        sa.Column("exchange", sa.String(8), primary_key=True),
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("is_trading_day", sa.Boolean, nullable=False),
        sa.Column("session_type", sa.String(16)),
        sa.Column("open_at", sa.DateTime(timezone=True)),
        sa.Column("close_at", sa.DateTime(timezone=True)),
        sa.Column("note", sa.Text),
        sa.Column("source_url", sa.Text, nullable=False),
        sa.Column("verified_on", sa.Date, nullable=False),
    )

    op.create_table(
        "system_health",
        sa.Column("component", sa.String(64), primary_key=True),
        sa.Column("ts", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("details", JSONB),
    )
    op.execute("SELECT create_hypertable('system_health', 'ts', chunk_time_interval => INTERVAL '7 days');")
    op.execute("SELECT add_retention_policy('system_health', INTERVAL '90 days');")


def downgrade() -> None:
    # Destructive: only for throw-away dev databases.
    op.drop_table("system_health")
    op.drop_table("trading_calendar")
    op.execute("DROP TRIGGER IF EXISTS audit_log_append_only ON audit_log;")
    op.drop_table("audit_log")
    op.execute("DROP TRIGGER IF EXISTS system_mode_changes_append_only ON system_mode_changes;")
    op.drop_table("system_mode_changes")
    op.drop_table("users")
    op.execute("DROP FUNCTION IF EXISTS nexus_forbid_mutation();")
