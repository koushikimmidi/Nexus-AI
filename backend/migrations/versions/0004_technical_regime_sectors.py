"""Phase 4: regimes, sector metrics, industry breadth, technical snapshots.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "regimes",
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("trend", sa.String(16), nullable=False),
        sa.Column("volatility", sa.String(16), nullable=False),
        sa.Column("breadth", sa.String(16), nullable=False),
        sa.Column("overlay", sa.String(16), nullable=False),
        sa.Column("risk_multiplier", sa.Float(53), nullable=False),
        sa.Column("inputs", JSONB, nullable=False),
        sa.Column("narrative", sa.Text, nullable=False),
        sa.Column("rule_version", sa.String(16), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
    )

    cols = [sa.Column(f"ret_{w}", sa.Float(53)) for w in (1, 5, 10, 20, 60, 120)]
    op.create_table(
        "sector_metrics",
        sa.Column("sector", sa.String(64), primary_key=True),
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("close", sa.Float(53), nullable=False),
        *cols,
        sa.Column("rs", sa.Float(53)),
        sa.Column("rs_ratio", sa.Float(53)),
        sa.Column("rs_momentum", sa.Float(53)),
        sa.Column("quadrant", sa.String(16)),
        sa.Column("method_version", sa.String(16), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "industry_breadth",
        sa.Column("industry", sa.String(128), primary_key=True),
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("members", sa.Integer, nullable=False),
        sa.Column("pct_above_50dma", sa.Float(53)),
        sa.Column("avg_ret_20_pct", sa.Float(53)),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "technical_snapshots",
        sa.Column("instrument_token", sa.BigInteger, primary_key=True),
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("values", JSONB, nullable=False),
        sa.Column("flags", JSONB, nullable=False),
        sa.Column("setups", JSONB, nullable=False),
        sa.Column("score_c1", sa.Float(53)),
        sa.Column("c1_components", JSONB),
        sa.Column("rs_rank", sa.Float(53)),
        sa.Column("engine_version", sa.String(16), nullable=False),
        sa.Column("indicator_version", sa.String(16), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tech_date_score", "technical_snapshots", ["date", "score_c1"])


def downgrade() -> None:
    for t in ("technical_snapshots", "industry_breadth", "sector_metrics", "regimes"):
        op.drop_table(t)
