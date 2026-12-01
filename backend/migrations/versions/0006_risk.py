"""Phase 6: risk config versions, risk decisions (both append-only), factor sensitivities.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def _append_only(t: str) -> None:
    op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {t} "
               "FOR EACH STATEMENT EXECUTE FUNCTION nexus_forbid_mutation();")


def upgrade() -> None:
    op.create_table(
        "risk_configs",
        sa.Column("version", sa.Integer, primary_key=True),
        sa.Column("config", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
    )
    _append_only("risk_configs")
    op.create_table(
        "risk_decisions",
        sa.Column("decision_id", UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("action", sa.String(24), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("approved", sa.Boolean, nullable=False),
        sa.Column("approved_qty", sa.Integer, nullable=False),
        sa.Column("risk_config_version", sa.Integer, nullable=False),
        sa.Column("engine_version", sa.String(16), nullable=False),
        sa.Column("record", JSONB, nullable=False),
        sa.Column("signature", sa.String(64), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),  # simulator | decision_engine | paper | live
    )
    op.create_index("ix_risk_decisions_created", "risk_decisions", ["created_at"])
    _append_only("risk_decisions")
    op.create_table(
        "factor_sensitivities",
        sa.Column("instrument_token", sa.BigInteger, primary_key=True),
        sa.Column("factor", sa.String(32), primary_key=True),
        sa.Column("window_days", sa.Integer, primary_key=True),
        sa.Column("as_of", sa.Date, primary_key=True),
        sa.Column("beta", sa.Float(53)),
        sa.Column("se", sa.Float(53)),
        sa.Column("r2", sa.Float(53)),
        sa.Column("n", sa.Integer, nullable=False),
        sa.Column("method", sa.String(32), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("factor_sensitivities")
    op.execute("DROP TRIGGER IF EXISTS risk_decisions_append_only ON risk_decisions;")
    op.drop_table("risk_decisions")
    op.execute("DROP TRIGGER IF EXISTS risk_configs_append_only ON risk_configs;")
    op.drop_table("risk_configs")
