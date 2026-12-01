"""Phase 13: learning loop — signal outcomes, calibration metrics, strategy health, improvement proposals.

calibration_metrics and strategy_health are append-only (each evaluation is a dated record). signal_outcomes rows are
updated only while pending; once final, code never changes them. Proposals change status only through an explicit,
audited decision.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

APPEND_ONLY = ["calibration_metrics", "strategy_health"]


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "signal_outcomes",
        sa.Column("signal_id", sa.String(36), primary_key=True),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("strategy_id", sa.String(64), nullable=False),
        sa.Column("strategy_version", sa.String(16), nullable=False),
        sa.Column("signal_date", sa.Date, nullable=False),
        sa.Column("accepted", sa.Boolean, nullable=False),  # Risk Engine approved
        sa.Column("kind", sa.String(16), nullable=False),  # actual / counterfactual
        sa.Column("status", sa.String(12), nullable=False),  # pending / final / no_fill / no_data / invalid
        sa.Column("hit", sa.Boolean),  # target before stop
        sa.Column("r_multiple", sa.Float(53)),
        sa.Column("exit_reason", sa.String(24)),
        sa.Column("bars_held", sa.Integer),
        sa.Column("mae_r", sa.Float(53)),
        sa.Column("mfe_r", sa.Float(53)),
        sa.Column("entry_price", sa.Float(53)),
        sa.Column("exit_price", sa.Float(53)),
        sa.Column("slippage_pct", sa.Float(53)),
        sa.Column("p_hat", sa.Float(53)),  # strategy hit-rate estimate known at signal time
        sa.Column("context", JSONB, nullable=False),
        _ts("evaluated_at"),
    )
    op.create_index("ix_signal_outcomes_strategy", "signal_outcomes", ["strategy_id", "signal_date"])
    op.create_table(
        "calibration_metrics",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("key", sa.String(96), nullable=False),
        sa.Column("n", sa.Integer, nullable=False),
        sa.Column("brier", sa.Float(53)),
        sa.Column("mean_pred", sa.Float(53)),
        sa.Column("hit_rate", sa.Float(53)),
        sa.Column("details", JSONB, nullable=False),
        sa.Column("method", sa.String(16), nullable=False),
        _ts("computed_at"),
    )
    op.create_index("ix_calibration_kind", "calibration_metrics", ["kind", "as_of"])
    op.create_table(
        "strategy_health",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("strategy_id", sa.String(64), nullable=False),
        sa.Column("version", sa.String(16), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("n_live", sa.Integer, nullable=False),
        sa.Column("mean_r_live", sa.Float(53)),
        sa.Column("n_backtest", sa.Integer, nullable=False),
        sa.Column("mean_r_backtest", sa.Float(53)),
        sa.Column("z", sa.Float(53)),
        sa.Column("p_degraded", sa.Float(53)),
        sa.Column("consecutive_losses", sa.Integer, nullable=False),
        sa.Column("slippage", JSONB, nullable=False),
        sa.Column("status", sa.String(12), nullable=False),  # OK / WATCH / DEGRADED / INSUFFICIENT
        sa.Column("reasons", JSONB, nullable=False),
        _ts("computed_at"),
    )
    op.create_table(
        "improvement_proposals",
        sa.Column("id", sa.BigInteger, primary_key=True),
        _ts("created_at"),
        sa.Column("kind", sa.String(24), nullable=False),  # strategy_state / rule_status / score_weights
        sa.Column("target", sa.String(96), nullable=False),
        sa.Column("proposal", JSONB, nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("status", sa.String(12), nullable=False),  # proposed / approved / rejected / withdrawn
        sa.Column("decided_by", sa.String(64)),
        _ts("decided_at", nullable=True),
        sa.Column("decision_note", sa.Text),
    )
    for t in APPEND_ONLY:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {t} "
                   "FOR EACH STATEMENT EXECUTE FUNCTION nexus_forbid_mutation();")


def downgrade() -> None:
    for t in ["improvement_proposals", "strategy_health", "calibration_metrics", "signal_outcomes"]:
        op.drop_table(t)
