"""Phase 12: opportunity scores, research runs, agent outputs, trade plans, research reports.

agent_outputs, trade_plans and research_reports are append-only: a research run's record cannot be rewritten after
the fact. research_runs rows are updated while the run progresses (steps, spend), then frozen by status.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

APPEND_ONLY = ["agent_outputs", "trade_plans", "research_reports"]


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "opportunity_scores",
        sa.Column("instrument_token", sa.BigInteger, primary_key=True),
        sa.Column("date", sa.Date, primary_key=True),
        sa.Column("score_version", sa.String(16), primary_key=True),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("score", sa.Float(53)),
        sa.Column("classification", sa.String(16), nullable=False),
        sa.Column("coverage", sa.Float(53), nullable=False),
        sa.Column("components", JSONB, nullable=False),
        _ts("computed_at"),
    )
    op.create_index("ix_opp_scores_date", "opportunity_scores", ["date", "score"])
    op.create_table(
        "research_runs",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),  # pre_market / post_market / weekly / manual
        sa.Column("status", sa.String(12), nullable=False),  # running / completed / partial / failed
        sa.Column("as_of", sa.Date, nullable=False),
        _ts("started_at"),
        _ts("finished_at", nullable=True),
        sa.Column("steps", JSONB, nullable=False),
        sa.Column("budget_inr", sa.Numeric(10, 2), nullable=False),
        sa.Column("spent_inr", sa.Numeric(10, 4), nullable=False),
        sa.Column("data_as_of", JSONB, nullable=False),
        sa.Column("versions", JSONB, nullable=False),
        sa.Column("summary", JSONB, nullable=False),
        sa.Column("triggered_by", sa.String(64), nullable=False),
    )
    op.create_table(
        "agent_outputs",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("run_id", sa.BigInteger),
        sa.Column("agent", sa.String(32), nullable=False),
        sa.Column("agent_version", sa.String(16), nullable=False),
        sa.Column("prompt_version", sa.String(32)),
        sa.Column("symbol", sa.String(64)),
        sa.Column("status", sa.String(12), nullable=False),  # ok / unavailable
        sa.Column("evidence_hash", sa.String(64), nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("output", JSONB, nullable=False),
        sa.Column("dropped_claims", JSONB, nullable=False),
        sa.Column("reason", sa.Text),
        sa.Column("llm_call_id", sa.BigInteger),
        _ts("created_at"),
    )
    op.create_index("ix_agent_outputs_symbol", "agent_outputs", ["symbol", "created_at"])
    op.create_table(
        "trade_plans",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("run_id", sa.BigInteger),
        sa.Column("signal_id", sa.String(36), nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("plan", JSONB, nullable=False),
        sa.Column("red_team_output_id", sa.BigInteger),
        _ts("created_at"),
    )
    op.create_table(
        "research_reports",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("run_id", sa.BigInteger),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("sections", JSONB, nullable=False),
        _ts("created_at"),
    )
    for t in APPEND_ONLY:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {t} "
                   "FOR EACH STATEMENT EXECUTE FUNCTION nexus_forbid_mutation();")


def downgrade() -> None:
    for t in ["research_reports", "trade_plans", "agent_outputs", "research_runs", "opportunity_scores"]:
        op.drop_table(t)
