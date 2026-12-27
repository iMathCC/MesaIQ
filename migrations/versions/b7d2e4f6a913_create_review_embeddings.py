"""create review_embeddings

Revision ID: b7d2e4f6a913
Revises: a3c1d7e5b210
Create Date: 2026-12-27 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "b7d2e4f6a913"
down_revision: str | Sequence[str] | None = "a3c1d7e5b210"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the table of review vectors. The search is exact, so it has no vector index."""
    op.create_table(
        "review_embeddings",
        sa.Column("review_id", sa.UUID(), nullable=False),
        sa.Column("embedding", Vector(384), nullable=False),
        sa.Column("model_name", sa.String(length=100), nullable=False),
        sa.Column("model_revision", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["review_id"],
            ["reviews.id"],
            name=op.f("fk_review_embeddings_review_id_reviews"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("review_id", name=op.f("pk_review_embeddings")),
    )


def downgrade() -> None:
    """Drop the vectors. They can be generated again from the reviews."""
    op.drop_table("review_embeddings")
