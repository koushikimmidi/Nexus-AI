"""Phase 3: data-quality incidents and runs, corporate actions, market breadth, macro series/observations.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dq_runs",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("scope", sa.String(64), nullable=False),
        sa.Column("instruments", sa.Integer, nullable=False, server_default="0"),
        sa.Column("summary", JSONB),
        sa.Column("notes", JSONB),
    )

    op.create_table(
        "data_quality_incidents",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("check_name", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(8), nullable=False),  # info | warn | error
        sa.Column("instrument_token", sa.BigInteger),
        sa.Column("subject", sa.String(64), nullable=False),  # e.g. a date or series id; part of the dedup key
        sa.Column("details", JSONB),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),  # open | acknowledged | resolved
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("last_run_id", sa.BigInteger),
        sa.UniqueConstraint("check_name", "instrument_token", "subject", name="uq_dq_incident_key"),
    )
    op.create_index("ix_dq_status", "data_quality_incidents", ["status", "severity"])

    op.create_table(
        "corporate_actions",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("ex_date", sa.Date, nullable=False),
        sa.Column("action_type", sa.String(16), nullable=False),  # split | bonus | consolidation | unknown
        sa.Column("price_factor", sa.Numeric(18, 10), nullable=False),  # multiply pre-ex prices by this
        sa.Column("ratio_label", sa.String(32)),
        sa.Column("source", sa.String(16), nullable=False),  # detected | manual
        sa.Column("status", sa.String(16), nullable=False),  # candidate | confirmed | rejected
        sa.Column("evidence", JSONB),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_by", sa.String(64)),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("instrument_token", "ex_date", "source", name="uq_ca_token_date_source"),
    )

    op.create_table(
        "market_breadth",
        sa.Column("universe", sa.String(64), primary_key=True),
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("members_used", sa.Integer, nullable=False),
        sa.Column("advances", sa.Integer, nullable=False),
        sa.Column("declines", sa.Integer, nullable=False),
        sa.Column("unchanged", sa.Integer, nullable=False),
        sa.Column("pct_above_20dma", sa.Float(53)),
        sa.Column("pct_above_50dma", sa.Float(53)),
        sa.Column("pct_above_200dma", sa.Float(53)),
        sa.Column("new_52w_highs", sa.Integer),
        sa.Column("new_52w_lows", sa.Integer),
        sa.Column("membership_point_in_time", sa.Boolean, nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("method_version", sa.String(16), nullable=False),
    )

    op.create_table(
        "macro_series",
        sa.Column("series_id", sa.String(64), primary_key=True),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("title", sa.Text),
        sa.Column("units", sa.Text),
        sa.Column("frequency", sa.String(16)),
        sa.Column("pit_method", sa.String(16), nullable=False),  # obs_lag | vintage
        sa.Column("lag_days", sa.Integer, nullable=False),
        sa.Column("category", sa.String(32)),
        sa.Column("last_fetched_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text),
    )
    op.create_table(
        "macro_observations",
        sa.Column("series_id", sa.String(64), primary_key=True),
        sa.Column("obs_date", sa.Date, primary_key=True),
        sa.Column("vintage_start", sa.Date, primary_key=True),
        sa.Column("value", sa.Float(53)),  # NULL = source reported missing
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_macro_obs_pub", "macro_observations", ["series_id", "published_at"])


def downgrade() -> None:
    for t in ("macro_observations", "macro_series", "market_breadth", "corporate_actions",
              "data_quality_incidents", "dq_runs"):
        op.drop_table(t)
