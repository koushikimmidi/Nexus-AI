"""Phase 10: news documents, clusters, entities, LLM classifications, LLM call ledger, eval labels, fetch runs.

documents, event_classifications, llm_calls and eval_labels are append-only. Clusters are mutable (size, sources,
verification grow as reports arrive).

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

APPEND_ONLY = ["documents", "event_classifications", "llm_calls", "eval_labels"]


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "news_clusters",
        sa.Column("id", sa.BigInteger, primary_key=True),
        _ts("first_published_at"),
        _ts("last_published_at"),
        sa.Column("headline", sa.Text, nullable=False),
        sa.Column("first_doc_id", sa.BigInteger),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("domains", JSONB, nullable=False),
        sa.Column("top_credibility", sa.String(12), nullable=False),
        sa.Column("verification", sa.String(12), nullable=False),  # CONFIRMED / UNVERIFIED / CONFLICTING
        sa.Column("simhash", sa.BigInteger, nullable=False),
        sa.Column("tokens", JSONB, nullable=False),
        sa.Column("relevant", sa.Boolean, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),  # new / classified / skipped / unavailable
        _ts("updated_at"),
    )
    op.create_index("ix_clusters_last", "news_clusters", ["last_published_at"])
    op.create_table(
        "documents",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("source_id", sa.String(48), nullable=False),
        sa.Column("source_kind", sa.String(12), nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("domain", sa.String(128)),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("summary", sa.Text),
        sa.Column("language", sa.String(16)),
        _ts("published_at"),
        sa.Column("published_estimated", sa.Boolean, nullable=False),
        _ts("ingested_at"),
        sa.Column("content_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("simhash", sa.BigInteger, nullable=False),
        sa.Column("credibility", sa.String(12), nullable=False),
        sa.Column("licence_class", sa.String(16), nullable=False),
        sa.Column("injection_flags", JSONB, nullable=False),
        sa.Column("cluster_id", sa.BigInteger, nullable=False),
    )
    op.create_index("ix_documents_cluster", "documents", ["cluster_id"])
    op.create_index("ix_documents_published", "documents", ["published_at"])
    op.create_table(
        "document_entities",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("doc_id", sa.BigInteger, nullable=False),
        sa.Column("cluster_id", sa.BigInteger, nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),  # company / commodity / country / regulator / sector / index
        sa.Column("ref", sa.String(64), nullable=False),  # NSE symbol or config key
        sa.Column("instrument_token", sa.BigInteger),
        sa.Column("mention", sa.Text, nullable=False),
        sa.Column("method", sa.String(12), nullable=False),  # alias / ticker / keyword
        sa.Column("score", sa.Float(53), nullable=False),
    )
    op.create_index("ix_doc_entities_ref", "document_entities", ["kind", "ref"])
    op.create_index("ix_doc_entities_cluster", "document_entities", ["cluster_id"])
    op.create_table(
        "llm_calls",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("agent", sa.String(32), nullable=False),
        sa.Column("model", sa.String(48), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("params", JSONB, nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False),
        sa.Column("output_tokens", sa.Integer, nullable=False),
        sa.Column("cache_read_tokens", sa.Integer, nullable=False),
        sa.Column("cache_write_tokens", sa.Integer, nullable=False),
        sa.Column("cost_inr", sa.Numeric(12, 4), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),  # ok / error / refusal / schema_error / budget_skipped
        sa.Column("error", sa.Text),
        sa.Column("latency_ms", sa.Integer),
        sa.Column("content_hash", sa.String(64)),
        sa.Column("request_id", sa.String(64)),
        _ts("created_at"),
    )
    op.create_index("ix_llm_calls_created", "llm_calls", ["created_at"])
    op.create_table(
        "event_classifications",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("cluster_id", sa.BigInteger, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("classifier_version", sa.String(16), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("taxonomy_version", sa.String(16), nullable=False),
        sa.Column("model", sa.String(48), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("sentiment", sa.String(12), nullable=False),
        sa.Column("novelty", sa.String(12), nullable=False),
        sa.Column("scope", sa.String(12), nullable=False),
        sa.Column("duration", sa.String(12), nullable=False),
        sa.Column("confidence", sa.Float(53), nullable=False),
        sa.Column("injection_suspected", sa.Boolean, nullable=False),
        sa.Column("entities", JSONB, nullable=False),
        sa.Column("dropped", JSONB, nullable=False),
        sa.Column("credibility_note", sa.Text),
        sa.Column("llm_call_id", sa.BigInteger),
        _ts("created_at"),
    )
    op.create_index("ix_classif_cluster", "event_classifications", ["cluster_id"])
    op.create_index("ix_classif_hash", "event_classifications", ["content_hash"])
    op.create_table(
        "eval_labels",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("cluster_id", sa.BigInteger, nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("direction", sa.String(12), nullable=False),
        sa.Column("entities", JSONB, nullable=False),
        sa.Column("note", sa.Text),
        sa.Column("labelled_by", sa.String(64), nullable=False),
        _ts("labelled_at"),
    )
    op.create_table(
        "news_fetch_runs",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("source_id", sa.String(48), nullable=False),
        _ts("started_at"),
        _ts("finished_at", nullable=True),
        sa.Column("status", sa.String(16), nullable=False),  # ok / error / rate_limited
        sa.Column("fetched", sa.Integer, nullable=False),
        sa.Column("inserted", sa.Integer, nullable=False),
        sa.Column("error", sa.Text),
    )
    op.create_index("ix_fetch_runs_source", "news_fetch_runs", ["source_id", "started_at"])
    for t in APPEND_ONLY:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {t} "
                   "FOR EACH STATEMENT EXECUTE FUNCTION nexus_forbid_mutation();")


def downgrade() -> None:
    for t in ["news_fetch_runs", "eval_labels", "event_classifications", "llm_calls", "document_entities",
              "documents", "news_clusters"]:
        op.drop_table(t)
