"""Phase 9: imported files, point-in-time financial statements, ownership, flows, deals, surveillance, corporate
events, fundamental snapshots.

Statements, shareholding, flows, deals and the import registry are append-only: a restatement is a new version, never
an edit. Surveillance memberships and corporate events may only have their validity closed / be marked superseded.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

APPEND_ONLY = ["imported_files", "financial_statements", "shareholding", "institutional_flows", "bulk_block_deals"]


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "imported_files",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("file_name", sa.Text, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        sa.Column("source_note", sa.Text),
        _ts("published_at"),
        _ts("imported_at"),
        sa.Column("imported_by", sa.String(64), nullable=False),
        sa.Column("result", JSONB, nullable=False),
    )
    op.create_table(
        "financial_statements",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("period_start", sa.Date),
        sa.Column("period_end", sa.Date, nullable=False),
        sa.Column("period_type", sa.String(4), nullable=False),  # Q, H, 9M, FY (flows) or I (instant / balance sheet)
        sa.Column("consolidated", sa.Boolean, nullable=False),
        sa.Column("line_item", sa.String(48), nullable=False),
        sa.Column("value", sa.Numeric(24, 4), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="INR"),
        sa.Column("version", sa.Integer, nullable=False),
        _ts("published_at"),
        sa.Column("source_file_id", UUID(as_uuid=True), nullable=False),
        _ts("created_at"),
        sa.UniqueConstraint("instrument_token", "period_end", "period_type", "consolidated", "line_item", "version",
                            name="uq_fin_stmt_version"),
    )
    op.create_index("ix_fin_stmt_token_pub", "financial_statements", ["instrument_token", "published_at"])
    op.create_table(
        "shareholding",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("quarter_end", sa.Date, nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("pct", sa.Numeric(8, 4), nullable=False),
        sa.Column("pledged_pct", sa.Numeric(8, 4)),
        _ts("published_at"),
        sa.Column("source_file_id", UUID(as_uuid=True), nullable=False),
        sa.UniqueConstraint("instrument_token", "quarter_end", "category", "published_at", name="uq_shareholding"),
    )
    op.create_table(
        "institutional_flows",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("date", sa.Date, nullable=False),
        sa.Column("category", sa.String(8), nullable=False),  # FII / DII
        sa.Column("segment", sa.String(16), nullable=False),
        sa.Column("buy_cr", sa.Numeric(18, 2), nullable=False),
        sa.Column("sell_cr", sa.Numeric(18, 2), nullable=False),
        sa.Column("net_cr", sa.Numeric(18, 2), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),  # PROVISIONAL / FINAL
        _ts("published_at"),
        sa.Column("source_file_id", UUID(as_uuid=True), nullable=False),
        sa.UniqueConstraint("date", "category", "segment", "status", name="uq_inst_flows"),
    )
    op.create_table(
        "bulk_block_deals",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("date", sa.Date, nullable=False),
        sa.Column("instrument_token", sa.BigInteger),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("deal_type", sa.String(8), nullable=False),  # BULK / BLOCK
        sa.Column("client", sa.Text, nullable=False),
        sa.Column("side", sa.String(4), nullable=False),  # BUY / SELL
        sa.Column("qty", sa.BigInteger, nullable=False),
        sa.Column("price", sa.Numeric(18, 4), nullable=False),
        _ts("published_at"),
        sa.Column("source_file_id", UUID(as_uuid=True), nullable=False),
        sa.UniqueConstraint("date", "symbol", "deal_type", "client", "side", "qty", "price", name="uq_deals"),
    )
    op.create_index("ix_deals_token_date", "bulk_block_deals", ["instrument_token", "date"])
    op.create_table(
        "surveillance_lists",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("instrument_token", sa.BigInteger),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("list_name", sa.String(16), nullable=False),  # ASM / GSM / ESM / T2T / SUSPENDED / FO_BAN
        sa.Column("stage", sa.String(32)),
        sa.Column("valid_from", sa.Date, nullable=False),
        sa.Column("valid_to", sa.Date),
        _ts("published_at"),
        sa.Column("source_file_id", UUID(as_uuid=True), nullable=False),
    )
    op.create_index("ix_surv_token", "surveillance_lists", ["instrument_token", "valid_from"])
    op.create_table(
        "corporate_events",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("instrument_token", sa.BigInteger),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("event_type", sa.String(24), nullable=False),  # RESULTS, BOARD_MEETING, AGM, DIVIDEND, ...
        sa.Column("event_date", sa.Date, nullable=False),
        sa.Column("purpose", sa.Text),
        _ts("published_at"),
        sa.Column("source_file_id", UUID(as_uuid=True), nullable=False),
        sa.UniqueConstraint("symbol", "event_type", "event_date", name="uq_corp_event"),
    )
    op.create_index("ix_corp_event_date", "corporate_events", ["event_date"])
    op.create_table(
        "fundamental_snapshots",
        sa.Column("instrument_token", sa.BigInteger, primary_key=True),
        sa.Column("as_of", sa.Date, primary_key=True),
        sa.Column("formula_version", sa.String(16), primary_key=True),
        sa.Column("basis", sa.String(16)),  # consolidated / standalone
        sa.Column("ratios", JSONB, nullable=False),
        sa.Column("forensic", JSONB, nullable=False),
        sa.Column("inputs", JSONB, nullable=False),
        sa.Column("score_c5", sa.Float(53)),
        sa.Column("c5_components", JSONB),
        sa.Column("score_c7", sa.Float(53)),
        sa.Column("c7_components", JSONB),
        sa.Column("notes", JSONB, nullable=False),
        _ts("computed_at"),
    )
    for t in APPEND_ONLY:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {t} "
                   "FOR EACH STATEMENT EXECUTE FUNCTION nexus_forbid_mutation();")


def downgrade() -> None:
    for t in ["fundamental_snapshots", "corporate_events", "surveillance_lists", *reversed(APPEND_ONLY)]:
        op.drop_table(t)
