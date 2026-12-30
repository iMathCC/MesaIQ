"""SQLAlchemy implementation of StatisticsRepository: every number is computed in SQL."""

from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Numeric, Result, Select, and_, cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.answers import (
    Coverage,
    IssueCount,
    IssueStatistics,
    Period,
    ReviewStatistics,
)
from mesaiq.application.dtos.embeddings import EmbeddingModel
from mesaiq.domain.enums import AnalysisStatus, AspectCategory, Sentiment
from mesaiq.infrastructure.database.models import Review as ReviewModel
from mesaiq.infrastructure.database.models import ReviewAnalysis as AnalysisModel
from mesaiq.infrastructure.database.models import ReviewAspect as AspectModel
from mesaiq.infrastructure.database.models import ReviewEmbedding as EmbeddingRow

_RATINGS = range(1, 6)


def current_analysis(config: AnalysisConfig) -> ColumnElement[bool]:
    """Join condition. The table allows one analysis per review and configuration."""
    return and_(
        AnalysisModel.review_id == ReviewModel.id,
        AnalysisModel.provider_name == config.provider_name,
        AnalysisModel.model_name == config.model_name,
        AnalysisModel.prompt_version == config.prompt_version,
        AnalysisModel.status == AnalysisStatus.COMPLETED.value,
    )


async def execute_with_analyses[*Columns](
    session: AsyncSession, statement: Select[*Columns]
) -> Result[*Columns]:
    """Run a query that uses ``current_analysis``. Every one of them must come through here."""
    # Until PostgreSQL has statistics of the tables, it expects one analysis and compares every
    # review with every analysis. LOCAL ends with the transaction. See evals/real/volume_notes.md.
    await session.execute(text("SET LOCAL enable_nestloop = off"))
    return await session.execute(statement)


def percentage(count: ColumnElement[int], total: ColumnElement[int] | int) -> ColumnElement[Any]:
    """Exact decimal division with two places, or NULL when there is nothing to divide by."""
    return func.round(cast(100 * count, Numeric) / func.nullif(total, 0), 2)


def _reviews_of(restaurant_id: UUID, period: Period) -> ColumnElement[bool]:
    """Reviews of the restaurant published in the period. Days are in UTC."""
    conditions = [ReviewModel.restaurant_id == restaurant_id]
    if period.start:
        conditions.append(
            ReviewModel.reviewed_at >= datetime.combine(period.start, time.min, tzinfo=UTC)
        )
    if period.end:
        after = datetime.combine(period.end + timedelta(days=1), time.min, tzinfo=UTC)
        conditions.append(ReviewModel.reviewed_at < after)
    return and_(*conditions)


class SqlAlchemyStatisticsRepository:
    """Repository adapter for metrics."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def review_statistics(
        self, *, restaurant_id: UUID, config: AnalysisConfig, period: Period
    ) -> ReviewStatistics:
        """Compute everything in one query, so that the numbers agree with each other."""
        analyzed = func.count(AnalysisModel.id)
        columns = [
            func.count().label("reviews"),
            func.round(func.avg(ReviewModel.rating), 2).label("average"),
            analyzed.label("analyzed"),
        ]
        for rating in _RATINGS:
            columns.append(
                func.count().filter(ReviewModel.rating == rating).label(f"rating_{rating}")
            )
        for sentiment in Sentiment:
            count = func.count().filter(AnalysisModel.overall_sentiment == sentiment.value)
            columns.append(count.label(f"{sentiment}_count"))
            columns.append(percentage(count, analyzed).label(f"{sentiment}_percentage"))
        stmt = (
            select(*columns)
            .select_from(ReviewModel)
            .outerjoin(AnalysisModel, current_analysis(config))
            .where(_reviews_of(restaurant_id, period))
        )
        row = (await execute_with_analyses(self._session, stmt)).one()._mapping
        return ReviewStatistics(
            reviews=row["reviews"],
            average_rating=None if row["average"] is None else float(row["average"]),
            ratings={rating: row[f"rating_{rating}"] for rating in _RATINGS},
            analyzed=row["analyzed"],
            sentiments={s.value: row[f"{s}_count"] for s in Sentiment},
            sentiment_percentages={s.value: float(row[f"{s}_percentage"] or 0) for s in Sentiment},
        )

    async def top_issues(
        self, *, restaurant_id: UUID, config: AnalysisConfig, period: Period, limit: int
    ) -> IssueStatistics:
        """Count each review once per category, even with several negative aspects in it."""
        analyzed: int = (
            await execute_with_analyses(
                self._session,
                select(func.count())
                .select_from(ReviewModel)
                .join(AnalysisModel, current_analysis(config))
                .where(_reviews_of(restaurant_id, period)),
            )
        ).scalar_one()
        count = func.count(ReviewModel.id.distinct())
        stmt = (
            select(
                AspectModel.category,
                count.label("reviews"),
                percentage(count, analyzed).label("percentage"),
            )
            .select_from(ReviewModel)
            .join(AnalysisModel, current_analysis(config))
            .join(AspectModel, AspectModel.analysis_id == AnalysisModel.id)
            .where(
                _reviews_of(restaurant_id, period),
                AspectModel.sentiment == Sentiment.NEGATIVE.value,
            )
            .group_by(AspectModel.category)
            .order_by(count.desc(), AspectModel.category)
            .limit(limit)
        )
        rows = (await execute_with_analyses(self._session, stmt)).all()
        return IssueStatistics(
            analyzed=analyzed,
            issues=[
                IssueCount(
                    category=AspectCategory(row.category),
                    reviews=row.reviews,
                    percentage=float(row.percentage or 0),
                )
                for row in rows
            ],
        )

    async def coverage(
        self, *, restaurant_id: UUID, config: AnalysisConfig, model: EmbeddingModel
    ) -> Coverage:
        """Count what each tool cannot see. The joins never duplicate a review."""
        stmt = (
            select(
                func.count().label("reviews"),
                func.count().filter(AnalysisModel.id.is_(None)).label("without_analysis"),
                func.count().filter(EmbeddingRow.review_id.is_(None)).label("without_vector"),
            )
            .select_from(ReviewModel)
            .outerjoin(AnalysisModel, current_analysis(config))
            .outerjoin(
                EmbeddingRow,
                and_(
                    EmbeddingRow.review_id == ReviewModel.id,
                    EmbeddingRow.model_name == model.name,
                    EmbeddingRow.model_revision == model.revision,
                ),
            )
            .where(ReviewModel.restaurant_id == restaurant_id)
        )
        row = (await execute_with_analyses(self._session, stmt)).one()
        return Coverage(
            reviews=row.reviews,
            without_analysis=row.without_analysis,
            without_vector=row.without_vector,
        )
