"""Store the fictional reviews, their fixed analyses and vectors in the test database."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from evals.answers.records import ANALYSES_PATH, MALICIOUS_REVIEWS_PATH, FixedAnalysis
from evals.search.records import REVIEWS_PATH, SearchReview
from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.ports.embedding_provider import EmbeddingProvider
from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.use_cases.generate_embeddings import GenerateEmbeddingsUseCase
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.entities.review import Review
from mesaiq.domain.enums import AnalysisStatus
from mesaiq.infrastructure.database.models import ReviewAnalysis, ReviewAspect

FIRST_DAY = datetime(2026, 7, 1, 12, tzinfo=UTC)


def load_reviews() -> list[SearchReview]:
    return SearchReview.load(REVIEWS_PATH) + SearchReview.load(MALICIOUS_REVIEWS_PATH)


async def store_dataset(
    uow_factory: Callable[[], UnitOfWork],
    session_factory: async_sessionmaker[AsyncSession],
    embeddings: EmbeddingProvider,
    config: AnalysisConfig,
    created: dict[str, UUID],
    fixed_ids: Mapping[str, UUID] | None = None,
) -> None:
    """Fill ``created`` with each restaurant as soon as it exists, so it can be deleted.

    ``fixed_ids`` chooses the identifiers of the restaurants; otherwise they are random.
    """
    reviews = load_reviews()
    by_id: dict[str, Review] = {}
    for name in dict.fromkeys(review.restaurant for review in reviews):
        restaurant = Restaurant(
            name=f"Avaliação das respostas: {name}", id=fixed_ids[name] if fixed_ids else uuid4()
        )
        mine = {
            r.id: Review(
                restaurant_id=restaurant.id,
                source_system="synthetic",
                external_id=r.id,
                rating=r.rating,
                content=r.content,
                reviewed_at=FIRST_DAY + timedelta(days=int(r.id[1:]) - 1),
            )
            for r in reviews
            if r.restaurant == name
        }
        by_id |= mine
        async with uow_factory() as uow:
            await uow.restaurants.create(restaurant)
            await uow.reviews.insert_many_if_not_exists(list(mine.values()))
            await uow.commit()
        created[name] = restaurant.id

    analyses, aspects = [], []
    for fixed in FixedAnalysis.load(ANALYSES_PATH):
        review = by_id[fixed.review_id]
        analysis_id = uuid4()
        analyses.append(
            ReviewAnalysis(
                id=analysis_id,
                review_id=review.id,
                provider_name=config.provider_name,
                model_name=config.model_name,
                prompt_version=config.prompt_version,
                status=AnalysisStatus.COMPLETED.value,
                overall_sentiment=fixed.sentiment.value,
            )
        )
        for aspect in fixed.aspects:
            category, sentiment = aspect.split(":")
            aspects.append(
                ReviewAspect(
                    analysis_id=analysis_id,
                    category=category,
                    sentiment=sentiment,
                    evidence=review.content,
                )
            )
    async with session_factory() as session:
        session.add_all(analyses)
        await session.flush()
        session.add_all(aspects)
        await session.commit()

    generate = GenerateEmbeddingsUseCase(uow_factory, embeddings)
    for restaurant_id in created.values():
        await generate.execute(restaurant_id=restaurant_id, limit=500)
