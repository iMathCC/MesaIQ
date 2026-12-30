"""SQLAlchemy implementation of PriorityRepository: every count is computed in SQL."""

from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Integer,
    Select,
    and_,
    case,
    cast,
    extract,
    func,
    literal_column,
    select,
)
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.priorities import Criticism, CriticismEvidence, MonthCount
from mesaiq.domain.enums import AspectCategory, Sentiment
from mesaiq.domain.month import Month
from mesaiq.infrastructure.database.models import Review as ReviewModel
from mesaiq.infrastructure.database.models import ReviewAnalysis as AnalysisModel
from mesaiq.infrastructure.database.models import ReviewAspect as AspectModel
from mesaiq.infrastructure.database.repositories.analysis_join import execute_with_analyses
from mesaiq.infrastructure.database.repositories.review_repository import to_review_entity
from mesaiq.infrastructure.database.repositories.statistics_repository import (
    current_analysis,
    percentage,
)

_CATEGORY_ORDER = {category.value: index for index, category in enumerate(AspectCategory)}


def _published_in(month: Month) -> ColumnElement[bool]:
    conditions = [ReviewModel.reviewed_at >= month.start]
    if month.end:
        conditions.append(ReviewModel.reviewed_at < month.end)
    return and_(*conditions)


def _criticized_reviews(
    restaurant_id: UUID, config: AnalysisConfig, month: Month
) -> Select[UUID, str, int, Sequence[str]]:
    """One row per review and category, however many negative aspects of it there are."""
    return (
        select(
            ReviewModel.id,
            AspectModel.category,
            ReviewModel.rating,
            func.array_agg(aggregate_order_by(AspectModel.evidence, AspectModel.id)).label(
                "excerpts"
            ),
        )
        .join(AnalysisModel, current_analysis(config))
        .join(AspectModel, AspectModel.analysis_id == AnalysisModel.id)
        .where(
            ReviewModel.restaurant_id == restaurant_id,
            _published_in(month),
            AspectModel.sentiment == Sentiment.NEGATIVE.value,
        )
        .group_by(ReviewModel.id, AspectModel.category)
    )


class SqlAlchemyPriorityRepository:
    """Repository adapter for the monthly report."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def use_snapshot(self) -> None:
        """The level goes back to the default when the connection returns to the pool."""
        await self._session.connection(execution_options={"isolation_level": "REPEATABLE READ"})

    async def months(self, *, restaurant_id: UUID, config: AnalysisConfig) -> list[MonthCount]:
        """Count the reviews of each month, whatever the time zone of the connection."""
        published = func.timezone(literal_column("'UTC'"), ReviewModel.reviewed_at)
        year = cast(extract("year", published), Integer).label("year")
        month = cast(extract("month", published), Integer).label("month")
        stmt = (
            select(
                year,
                month,
                func.count().label("reviews"),
                func.count(AnalysisModel.id).label("analyzed"),
            )
            .select_from(ReviewModel)
            .outerjoin(AnalysisModel, current_analysis(config))
            .where(ReviewModel.restaurant_id == restaurant_id)
            .group_by(year, month)
            .order_by(year.desc(), month.desc())
        )
        return [
            MonthCount(Month(row.year, row.month), row.reviews, row.analyzed)
            for row in await execute_with_analyses(self._session, stmt)
        ]

    async def criticisms(
        self, *, restaurant_id: UUID, config: AnalysisConfig, count: MonthCount
    ) -> list[Criticism]:
        """Order by the exact average: a rounded one could create ties."""
        criticized = _criticized_reviews(restaurant_id, config, count.month).subquery()
        reviews = func.count()
        average = func.avg(criticized.c.rating)
        stmt = (
            select(
                criticized.c.category,
                reviews.label("reviews"),
                percentage(reviews, count.analyzed).label("percentage"),
                func.round(average, 2).label("average_rating"),
            )
            .group_by(criticized.c.category)
            .order_by(reviews.desc(), average, case(_CATEGORY_ORDER, value=criticized.c.category))
        )
        return [
            Criticism(
                category=AspectCategory(row.category),
                reviews=row.reviews,
                percentage=float(row.percentage),
                average_rating=float(row.average_rating),
            )
            for row in await execute_with_analyses(self._session, stmt)
        ]

    async def evidence(
        self, *, restaurant_id: UUID, config: AnalysisConfig, month: Month, limit: int
    ) -> dict[AspectCategory, list[CriticismEvidence]]:
        """Number the reviews of each category in the database, and read only the first ones."""
        criticized = _criticized_reviews(restaurant_id, config, month).subquery()
        position = (
            func.row_number()
            .over(
                partition_by=criticized.c.category,
                order_by=(ReviewModel.rating, ReviewModel.reviewed_at.desc(), ReviewModel.id),
            )
            .label("position")
        )
        ranked = (
            select(criticized.c.id, criticized.c.category, criticized.c.excerpts, position)
            .join(ReviewModel, ReviewModel.id == criticized.c.id)
            .subquery()
        )
        stmt = (
            select(ReviewModel, ranked.c.category, ranked.c.excerpts)
            .join(ranked, ranked.c.id == ReviewModel.id)
            .where(ranked.c.position <= limit)
            .order_by(ranked.c.category, ranked.c.position)
        )
        found: dict[AspectCategory, list[CriticismEvidence]] = defaultdict(list)
        for review, category, excerpts in await execute_with_analyses(self._session, stmt):
            found[AspectCategory(category)].append(
                CriticismEvidence(to_review_entity(review), list(excerpts))
            )
        return found
