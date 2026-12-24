"""create review_analyses and review_aspects

Revision ID: a3c1d7e5b210
Revises: ffa029986434
Create Date: 2026-12-24 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3c1d7e5b210"
down_revision: str | Sequence[str] | None = "ffa029986434"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the analysis tables with fencing columns and B-tree indexes."""
    op.create_table(
        "review_analyses",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("review_id", sa.UUID(), nullable=False),
        sa.Column("provider_name", sa.String(length=50), nullable=False),
        sa.Column("model_name", sa.String(length=100), nullable=False),
        sa.Column("prompt_version", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="PENDING", nullable=False),
        sa.Column("overall_sentiment", sa.String(length=20), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("attempt_id", sa.UUID(), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')",
            name=op.f("ck_review_analyses_status_valid"),
        ),
        sa.CheckConstraint(
            "overall_sentiment IS NULL OR overall_sentiment IN ('positive', 'neutral', 'negative')",
            name=op.f("ck_review_analyses_overall_sentiment_valid"),
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name=op.f("ck_review_analyses_attempt_count_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["review_id"],
            ["reviews.id"],
            name=op.f("fk_review_analyses_review_id_reviews"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_analyses")),
        sa.UniqueConstraint(
            "review_id",
            "provider_name",
            "model_name",
            "prompt_version",
            name="uq_review_ai_config",
        ),
    )
    op.create_index("idx_review_analyses_review_id", "review_analyses", ["review_id"])
    op.create_index(
        "idx_review_analyses_lookup",
        "review_analyses",
        ["provider_name", "model_name", "prompt_version", "status"],
    )
    op.create_index(
        "ix_review_analyses_status_started_at",
        "review_analyses",
        ["status", "started_at"],
    )

    op.create_table(
        "review_aspects",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("analysis_id", sa.UUID(), nullable=False),
        sa.Column("category", sa.String(length=30), nullable=False),
        sa.Column("sentiment", sa.String(length=20), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "category IN ('food_quality', 'delivery', 'packaging', "
            "'customer_service', 'price_value', 'other')",
            name=op.f("ck_review_aspects_category_valid"),
        ),
        sa.CheckConstraint(
            "sentiment IN ('positive', 'neutral', 'negative')",
            name=op.f("ck_review_aspects_sentiment_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["analysis_id"],
            ["review_analyses.id"],
            name=op.f("fk_review_aspects_analysis_id_review_analyses"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_aspects")),
    )
    op.create_index("ix_review_aspects_analysis_id", "review_aspects", ["analysis_id"])
    op.create_index(
        "ix_review_aspects_category_sentiment",
        "review_aspects",
        ["category", "sentiment"],
    )


def downgrade() -> None:
    """Drop the analysis tables."""
    op.drop_table("review_aspects")
    op.drop_table("review_analyses")
