"""SQLAlchemy implementation of EmbeddingRepository, with exact search through pgvector."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from mesaiq.application.dtos.embeddings import (
    EmbeddingModel,
    PendingReview,
    ReviewVector,
    SearchHit,
)
from mesaiq.infrastructure.database.models import Review as ReviewModel
from mesaiq.infrastructure.database.models import ReviewEmbedding as EmbeddingRow
from mesaiq.infrastructure.database.repositories.review_repository import to_review_entity


def _is_of(model: EmbeddingModel) -> ColumnElement[bool]:
    return (EmbeddingRow.model_name == model.name) & (EmbeddingRow.model_revision == model.revision)


def _pending(
    columns: Select[*tuple[Any, ...]], restaurant_id: UUID, model: EmbeddingModel
) -> Select[*tuple[Any, ...]]:
    """Keep the reviews of the restaurant that have no vector of the model."""
    return (
        columns.select_from(ReviewModel)
        .outerjoin(EmbeddingRow, (EmbeddingRow.review_id == ReviewModel.id) & _is_of(model))
        .where(ReviewModel.restaurant_id == restaurant_id, EmbeddingRow.review_id.is_(None))
    )


class SqlAlchemyEmbeddingRepository:
    """Repository adapter for review vectors."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_pending(
        self, *, restaurant_id: UUID, model: EmbeddingModel, limit: int
    ) -> list[PendingReview]:
        """List reviews without a vector of the model, ordered by id."""
        stmt = (
            _pending(select(ReviewModel.id, ReviewModel.content), restaurant_id, model)
            .order_by(ReviewModel.id)
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).all()
        return [PendingReview(review_id=row.id, content=row.content) for row in rows]

    async def count_pending(self, *, restaurant_id: UUID, model: EmbeddingModel) -> int:
        """Count the reviews without a vector of the model."""
        stmt = _pending(select(func.count()), restaurant_id, model)
        count: int = (await self._session.execute(stmt)).scalar_one()
        return count

    async def save_many(self, *, vectors: Sequence[ReviewVector], model: EmbeddingModel) -> int:
        """Upsert the vectors, leaving alone those that already exist for the model."""
        if not vectors:
            return 0
        insert = pg_insert(EmbeddingRow).values(
            [
                {
                    "review_id": item.review_id,
                    "embedding": item.vector,
                    "model_name": model.name,
                    "model_revision": model.revision,
                }
                # Always the same order, so that concurrent runs cannot deadlock.
                for item in sorted(vectors, key=lambda item: item.review_id)
            ]
        )
        stmt = insert.on_conflict_do_update(
            index_elements=[EmbeddingRow.review_id],
            set_={
                "embedding": insert.excluded.embedding,
                "model_name": insert.excluded.model_name,
                "model_revision": insert.excluded.model_revision,
                "created_at": func.now(),
            },
            where=or_(
                EmbeddingRow.model_name != model.name,
                EmbeddingRow.model_revision != model.revision,
            ),
        ).returning(EmbeddingRow.review_id)
        return len((await self._session.execute(stmt)).scalars().all())

    async def search(
        self, *, restaurant_id: UUID, model: EmbeddingModel, vector: list[float], limit: int
    ) -> list[SearchHit]:
        """Compare the question with every vector of the restaurant (no approximate index)."""
        distance = EmbeddingRow.embedding.cosine_distance(vector)
        stmt = (
            select(ReviewModel, distance)
            .join(EmbeddingRow, EmbeddingRow.review_id == ReviewModel.id)
            .where(ReviewModel.restaurant_id == restaurant_id, _is_of(model))
            .order_by(distance, ReviewModel.id)
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).all()
        return [
            SearchHit(review=to_review_entity(review), similarity=1 - float(value))
            for review, value in rows
        ]
