"""Phase 2: Kite sessions, instruments, index constituents, candles, ticks, backfill jobs, broker snapshots.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "kite_sessions",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("kite_user_id", sa.String(32), nullable=False),
        sa.Column("access_token_enc", sa.Text, nullable=False),
        sa.Column("login_time", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("invalidated_at", sa.DateTime(timezone=True)),
        sa.Column("invalidated_reason", sa.Text),
    )

    op.create_table(
        "instruments",
        sa.Column("instrument_token", sa.BigInteger, primary_key=True),
        sa.Column("exchange_token", sa.BigInteger, nullable=False),
        sa.Column("tradingsymbol", sa.String(64), nullable=False),
        sa.Column("name", sa.Text),
        sa.Column("exchange", sa.String(8), nullable=False),
        sa.Column("segment", sa.String(16), nullable=False),
        sa.Column("instrument_type", sa.String(8), nullable=False),
        sa.Column("lot_size", sa.Integer, nullable=False),
        sa.Column("tick_size", sa.Numeric(12, 4), nullable=False),
        sa.Column("expiry", sa.Date),
        sa.Column("strike", sa.Numeric(14, 4)),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delisted_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_instruments_symbol", "instruments", ["exchange", "tradingsymbol"])

    op.create_table(
        "instrument_history",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("field", sa.String(32), nullable=False),
        sa.Column("old", sa.Text),
        sa.Column("new", sa.Text),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
    )

    op.create_table(
        "index_constituents",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("index_name", sa.String(64), nullable=False),
        sa.Column("tradingsymbol", sa.String(64), nullable=False),
        sa.Column("isin", sa.String(16)),
        sa.Column("company_name", sa.Text),
        sa.Column("industry", sa.Text),
        sa.Column("instrument_token", sa.BigInteger),
        sa.Column("valid_from", sa.Date, nullable=False),
        sa.Column("valid_to", sa.Date),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("published_at", sa.Date, nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_constituents_index", "index_constituents", ["index_name", "valid_to"])

    for table, extra_pk in (("candles_1d", ()), ("candles_intraday", ("interval",))):
        cols = [
            sa.Column("instrument_token", sa.BigInteger, primary_key=True),
            *[sa.Column(c, sa.String(12), primary_key=True) for c in extra_pk],
            sa.Column("ts", sa.DateTime(timezone=True), primary_key=True),
            sa.Column("open", sa.Float(53), nullable=False),
            sa.Column("high", sa.Float(53), nullable=False),
            sa.Column("low", sa.Float(53), nullable=False),
            sa.Column("close", sa.Float(53), nullable=False),
            sa.Column("volume", sa.BigInteger, nullable=False),
            sa.Column("oi", sa.BigInteger),
            sa.Column("source", sa.String(16), nullable=False),
            sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        ]
        op.create_table(table, *cols)
    op.execute("SELECT create_hypertable('candles_1d', 'ts', chunk_time_interval => INTERVAL '365 days');")
    op.execute("SELECT create_hypertable('candles_intraday', 'ts', chunk_time_interval => INTERVAL '7 days');")
    op.execute(
        "ALTER TABLE candles_intraday SET (timescaledb.compress, "
        "timescaledb.compress_segmentby = 'instrument_token, interval');"
    )
    op.execute("SELECT add_compression_policy('candles_intraday', INTERVAL '30 days');")

    op.create_table(
        "ticks",
        sa.Column("instrument_token", sa.BigInteger, primary_key=True),
        sa.Column("ts", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("seq", sa.Integer, primary_key=True),
        sa.Column("ltp", sa.Float(53), nullable=False),
        sa.Column("volume", sa.BigInteger),
        sa.Column("oi", sa.BigInteger),
        sa.Column("depth", JSONB),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute("SELECT create_hypertable('ticks', 'ts', chunk_time_interval => INTERVAL '1 day');")
    op.execute("SELECT add_retention_policy('ticks', INTERVAL '7 days');")

    op.create_table(
        "backfill_jobs",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("interval", sa.String(12), nullable=False),
        sa.Column("range_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("range_to", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("rows", sa.Integer, nullable=False, server_default="0"),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("error", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_backfill_status", "backfill_jobs", ["status", "created_at"])

    op.create_table(
        "kite_interval_limits",
        sa.Column("interval", sa.String(12), primary_key=True),
        sa.Column("max_days", sa.Integer, nullable=False),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text),
    )

    op.create_table(
        "broker_snapshots",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),  # holdings | positions | margins | profile
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
    )
    op.create_index("ix_broker_snapshots_kind_ts", "broker_snapshots", ["kind", "ts"])


def downgrade() -> None:
    for t in (
        "broker_snapshots", "kite_interval_limits", "backfill_jobs", "ticks", "candles_intraday", "candles_1d",
        "index_constituents", "instrument_history", "instruments", "kite_sessions",
    ):
        op.drop_table(t)
