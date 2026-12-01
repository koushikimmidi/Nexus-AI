"""Phase 11: knowledge graph (entities, relationships, claims), transmission rules, event studies, market events and
event impacts.

Event-study results and rule-performance rows are append-only (each run is a new versioned study). Claims keep their
evidence fixed; only the verification status changes, and every change is audited.

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

APPEND_ONLY = ["event_study_results", "transmission_rule_performance"]


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "kg_entities",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("type", sa.String(24), nullable=False),  # company/industry/index/commodity/country/regulator/...
        sa.Column("key", sa.String(128), nullable=False),  # symbol for companies, config key otherwise
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("aliases", JSONB, nullable=False),
        sa.Column("instrument_token", sa.BigInteger),
        _ts("created_at"),
        sa.UniqueConstraint("type", "key", name="uq_kg_entity"),
    )
    op.create_table(
        "kg_relationships",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("from_id", sa.BigInteger, nullable=False),
        sa.Column("to_id", sa.BigInteger, nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("weight", sa.Float(53)),
        sa.Column("unit", sa.String(24)),  # pct_revenue / pct_cost / flag / ...
        sa.Column("valid_from", sa.Date),
        sa.Column("valid_to", sa.Date),
        sa.Column("confidence", sa.Float(53), nullable=False),
        sa.Column("verified", sa.Boolean, nullable=False),
        sa.Column("source_kind", sa.String(16), nullable=False),  # exchange / manual / extracted
        _ts("created_at"),
        _ts("updated_at"),
    )
    op.create_index("ix_kg_rel_from", "kg_relationships", ["from_id", "type"])
    op.create_index("ix_kg_rel_to", "kg_relationships", ["to_id", "type"])
    op.create_table(
        "kg_claims",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("rel_id", sa.BigInteger, nullable=False),
        sa.Column("source_kind", sa.String(16), nullable=False),
        sa.Column("source_ref", sa.Text, nullable=False),  # URL, file name or index file
        sa.Column("page", sa.Integer),
        sa.Column("quote", sa.Text),
        sa.Column("confidence", sa.Float(53), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),  # pending / verified / rejected
        sa.Column("extractor_version", sa.String(32)),
        _ts("extracted_at"),
        sa.Column("reviewed_by", sa.String(64)),
        _ts("reviewed_at", nullable=True),
    )
    op.create_index("ix_kg_claims_rel", "kg_claims", ["rel_id"])
    op.create_table(
        "transmission_rules",
        sa.Column("rule_id", sa.String(48), primary_key=True),
        sa.Column("version", sa.String(16), primary_key=True),
        sa.Column("trigger", JSONB, nullable=False),
        sa.Column("affected", JSONB, nullable=False),
        sa.Column("horizon_days", sa.Integer, nullable=False),
        sa.Column("rationale", sa.Text, nullable=False),
        sa.Column("status", sa.String(12), nullable=False),  # UNVALIDATED / VALIDATED / DECAYING / RETIRED
        sa.Column("status_reason", sa.Text),
        _ts("status_at"),
    )
    op.create_table(
        "event_study_results",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("study_id", sa.String(64), nullable=False),
        sa.Column("version", sa.String(16), nullable=False),
        sa.Column("rule_id", sa.String(48)),
        sa.Column("group_key", sa.String(96), nullable=False),
        sa.Column("window", sa.String(12), nullable=False),
        sa.Column("n", sa.Integer, nullable=False),
        sa.Column("mean", sa.Float(53)),
        sa.Column("median", sa.Float(53)),
        sa.Column("hit_rate", sa.Float(53)),
        sa.Column("std", sa.Float(53)),
        sa.Column("p_raw", sa.Float(53)),
        sa.Column("p_adj", sa.Float(53)),
        sa.Column("date_from", sa.Date),
        sa.Column("date_to", sa.Date),
        sa.Column("regime_breakdown", JSONB, nullable=False),
        _ts("computed_at"),
    )
    op.create_index("ix_event_study_rule", "event_study_results", ["rule_id", "computed_at"])
    op.create_table(
        "transmission_rule_performance",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("rule_id", sa.String(48), nullable=False),
        sa.Column("version", sa.String(16), nullable=False),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("n", sa.Integer, nullable=False),
        sa.Column("hit_rate", sa.Float(53)),
        sa.Column("mean_ar", sa.Float(53)),
        sa.Column("p_adj", sa.Float(53)),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("reason", sa.Text),
        _ts("computed_at"),
    )
    op.create_table(
        "market_events",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),  # news / factor_shock
        sa.Column("source_ref", sa.String(64), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("headline", sa.Text, nullable=False),
        _ts("first_published_at"),
        _ts("detected_at"),
        sa.Column("verification", sa.String(12), nullable=False),
        sa.Column("scope", sa.String(12)),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("model_versions", JSONB, nullable=False),
        _ts("updated_at"),
        sa.UniqueConstraint("kind", "source_ref", name="uq_market_event"),
    )
    op.create_index("ix_market_events_pub", "market_events", ["first_published_at"])
    op.create_table(
        "event_impacts",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("event_id", sa.BigInteger, nullable=False),
        sa.Column("instrument_token", sa.BigInteger, nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("order", sa.Integer, nullable=False),  # 1 named, 2 graph neighbour, 3 rule/factor channel
        sa.Column("relationship_path", JSONB, nullable=False),
        sa.Column("expected_direction", sa.String(10), nullable=False),
        sa.Column("move_lo", sa.Float(53)),
        sa.Column("move_hi", sa.Float(53)),
        sa.Column("horizon_days", sa.Integer, nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("priced_in_status", sa.String(24), nullable=False),
        sa.Column("abnormal_return", sa.Float(53)),
        sa.Column("confidence", sa.String(8), nullable=False),
        sa.Column("rule_id", sa.String(48)),
        sa.Column("rule_status", sa.String(12)),
        _ts("computed_at"),
        sa.UniqueConstraint("event_id", "instrument_token", "rule_id", name="uq_event_impact"),
    )
    op.create_index("ix_event_impacts_token", "event_impacts", ["instrument_token", "computed_at"])
    for t in APPEND_ONLY:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {t} "
                   "FOR EACH STATEMENT EXECUTE FUNCTION nexus_forbid_mutation();")


def downgrade() -> None:
    for t in ["event_impacts", "market_events", "transmission_rule_performance", "event_study_results",
              "transmission_rules", "kg_claims", "kg_relationships", "kg_entities"]:
        op.drop_table(t)
