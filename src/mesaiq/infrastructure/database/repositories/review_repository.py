"""SQLAlchemy implementation of ReviewRepository."""

from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.reviews import ReviewWithAnalysis
from mesaiq.domain.entities.review import Review as ReviewEntity
from mesaiq.infrastructure.database.models import Review as ReviewModel
from mesaiq.infrastructure.database.models import ReviewAnalysis as AnalysisModel
from mesaiq.infrastructure.database.models import ReviewAspect as AspectModel
from mesaiq.infrastructure.database.repositories.analysis_join import execute_with_analyses
from mesaiq.infrastructure.database.repositories.analysis_repository import to_analysis_entity

DEFAULT_BATCH_SIZE = 500


def to_review_entity(model: ReviewModel) -> ReviewEntity:
    """Map a review row to the domain entity."""
    return ReviewEntity(
        id=model.id,
        restaurant_id=model.restaurant_id,
        source_system=model.source_system,
        external_id=model.external_id,
        rating=model.rating,
        content=model.content,
        reviewed_at=model.reviewed_at,
        imported_at=model.imported_at,
    )


class SqlAlchemyReviewRepository:
    """Repository adapter for Review persistence using SQLAlchemy async and PostgreSQL."""

    def __init__(self, session: AsyncSession, batch_size: int = DEFAULT_BATCH_SIZE) -> None:
        self._session = session
        self._batch_size = batch_size

    async def insert_many_if_not_exists(
        self,
        reviews: list[ReviewEntity],
    ) -> tuple[int, int]:
        """Atomically insert reviews in batches using PostgreSQL ON CONFLICT DO NOTHING.

        Uses the composite unique constraint (restaurant_id, source_system, external_id).
        All batches execute within the same Unit of Work session/transaction.

        Returns:
            tuple[int, int]: (inserted_count, skipped_count)
        """
        if not reviews:
            return 0, 0

        total_inserted = 0

        for i in range(0, len(reviews), self._batch_size):
            batch = reviews[i : i + self._batch_size]
            values = [
                {
                    "id": review.id,
                    "restaurant_id": review.restaurant_id,
                    "source_system": review.source_system,
                    "external_id": review.external_id,
                    "rating": review.rating,
                    "content": review.content,
                    "reviewed_at": review.reviewed_at,
                    "imported_at": review.imported_at,
                }
                for review in batch
            ]

            stmt = (
                pg_insert(ReviewModel)
                .values(values)
                .on_conflict_do_nothing(constraint="uq_reviews_restaurant_source_external")
                .returning(ReviewModel.id)
            )

            result = await self._session.execute(stmt)
            inserted_rows = result.scalars().all()
            total_inserted += len(inserted_rows)

        total_skipped = len(reviews) - total_inserted
        return total_inserted, total_skipped

    async def count_by_restaurant(self, restaurant_id: UUID) -> int:
        """Count the reviews of a restaurant."""
        stmt = (
            select(func.count())
            .select_from(ReviewModel)
            .where(ReviewModel.restaurant_id == restaurant_id)
        )
        return (await self._session.execute(stmt)).scalar_one()

    async def find(self, *, restaurant_id: UUID, review_id: UUID) -> ReviewEntity | None:
        """Fetch one review by id, only if it belongs to the restaurant."""
        return await self._find_one(restaurant_id, ReviewModel.id == review_id)

    async def find_by_external_id(
        self, *, restaurant_id: UUID, source_system: str, external_id: str
    ) -> ReviewEntity | None:
        """Fetch one review by its original identifier within the restaurant."""
        return await self._find_one(
            restaurant_id,
            (ReviewModel.source_system == source_system) & (ReviewModel.external_id == external_id),
        )

    async def _find_one(
        self, restaurant_id: UUID, condition: ColumnElement[bool]
    ) -> ReviewEntity | None:
        stmt = select(ReviewModel).where(ReviewModel.restaurant_id == restaurant_id, condition)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return None if row is None else to_review_entity(row)

    async def list_with_analysis(
        self,
        *,
        restaurant_id: UUID,
        config: AnalysisConfig,
        limit: int,
        offset: int,
    ) -> list[ReviewWithAnalysis]:
        """List one page with two queries: reviews plus analyses, then all aspects."""
        # uq_review_ai_config allows at most one analysis per review and configuration,
        # so the join never duplicates a review.
        stmt = (
            select(ReviewModel, AnalysisModel)
            .outerjoin(
                AnalysisModel,
                (AnalysisModel.review_id == ReviewModel.id)
                & (AnalysisModel.provider_name == config.provider_name)
                & (AnalysisModel.model_name == config.model_name)
                & (AnalysisModel.prompt_version == config.prompt_version),
            )
            .where(ReviewModel.restaurant_id == restaurant_id)
            .order_by(ReviewModel.reviewed_at.desc(), ReviewModel.id.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await execute_with_analyses(self._session, stmt)).all()

        aspects: dict[UUID, list[AspectModel]] = {
            analysis.id: [] for _, analysis in rows if analysis is not None
        }
        if aspects:
            aspect_stmt = (
                select(AspectModel)
                .where(AspectModel.analysis_id.in_(aspects))
                .order_by(AspectModel.category, AspectModel.id)
            )
            for aspect in (await self._session.execute(aspect_stmt)).scalars():
                aspects[aspect.analysis_id].append(aspect)

        return [
            ReviewWithAnalysis(
                review=to_review_entity(review),
                analysis=to_analysis_entity(analysis, aspects[analysis.id])
                if analysis is not None
                else None,
            )
            for review, analysis in rows
        ]
