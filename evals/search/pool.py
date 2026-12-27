"""Run both searches once and write the file to be labeled blindly.

    MESAIQ_TEST_DATABASE_URL=... uv run python -m evals.search.pool

Uses the real model and use cases on the ``mesaiq_test`` database, and deletes what it
created. Prints no result: whoever labels must not know which method found each review.
"""

import asyncio
import os
import random
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from evals.search.records import (
    LABELS_PATH,
    METHODS,
    ORIGIN_PATH,
    QUESTIONS_PATH,
    REVIEWS_PATH,
    TOP,
    LabelItem,
    Method,
    Origin,
    Question,
    SearchReview,
    save,
)
from mesaiq.application.use_cases.generate_embeddings import GenerateEmbeddingsUseCase
from mesaiq.application.use_cases.search_reviews import SearchReviewsUseCase
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.entities.review import Review
from mesaiq.infrastructure.ai.local_embedding_adapter import LocalEmbeddingAdapter
from mesaiq.infrastructure.database.models import Restaurant as RestaurantModel
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork

SHUFFLE_SEED = 20261227

# Results of one search: (review id, score), best first.
Ranking = Sequence[tuple[str, float]]

# The terms are combined with OR and ordered by relevance. Requiring every term, which is
# the default of PostgreSQL, would return almost nothing for a question in natural language.
TEXT_SEARCH = text("""
    WITH question AS (
        SELECT string_agg(quote_literal(lexeme), ' | ')::tsquery AS terms
        FROM unnest(to_tsvector('portuguese', :question))
    )
    SELECT external_id, ts_rank(to_tsvector('portuguese', content), terms) AS score
    FROM reviews, question
    WHERE restaurant_id = :restaurant_id AND to_tsvector('portuguese', content) @@ terms
    ORDER BY score DESC, external_id
    LIMIT :limit
""")


async def text_search(
    session: AsyncSession, restaurant_id: UUID, question: str, limit: int = TOP
) -> list[tuple[str, float]]:
    """Portuguese full-text search of PostgreSQL within one restaurant."""
    rows = await session.execute(
        TEXT_SEARCH, {"question": question, "restaurant_id": restaurant_id, "limit": limit}
    )
    return [(row.external_id, float(row.score)) for row in rows]


def build_pool(
    questions: Sequence[Question],
    contents: Mapping[str, str],
    rankings: Mapping[tuple[str, Method], Ranking],
    seed: int = SHUFFLE_SEED,
) -> tuple[list[LabelItem], list[Origin]]:
    """Merge the results of each question, without repetition and in random order."""
    shuffle = random.Random(seed).shuffle  # noqa: S311 - reproducibility, not security
    items: list[LabelItem] = []
    origins: list[Origin] = []
    for question in questions:
        found = {m: rankings[question.id, m][:TOP] for m in METHODS}
        item_of: dict[str, str] = {}
        if question.kind != "no_answer":
            # Sorted first, so that the order depends only on the seed.
            pool = sorted({review_id for ranking in found.values() for review_id, _ in ranking})
            shuffle(pool)
            for review_id in pool:
                item_of[review_id] = f"i{len(items) + 1:03}"
                items.append(
                    LabelItem(
                        id=item_of[review_id],
                        question=question.question,
                        review=contents[review_id],
                        relevant=None,
                    )
                )
        origins += [
            Origin(
                question_id=question.id,
                method=method,
                rank=rank,
                review_id=review_id,
                score=score,
                item=item_of.get(review_id),
            )
            for method, ranking in found.items()
            for rank, (review_id, score) in enumerate(ranking, start=1)
        ]
    return items, origins


async def run_searches(
    url: str, reviews: Sequence[SearchReview], questions: Sequence[Question]
) -> dict[tuple[str, Method], Ranking]:
    """Store the reviews, run every question on both methods and delete the reviews."""
    engine = create_async_engine(url)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    provider = LocalEmbeddingAdapter()
    restaurants = {
        name: Restaurant(name=f"Avaliação: {name}") for name in {r.restaurant for r in reviews}
    }

    def uow() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(factory)

    try:
        async with uow() as unit:
            for restaurant in restaurants.values():
                await unit.restaurants.create(restaurant)
            await unit.reviews.insert_many_if_not_exists(
                [
                    Review(
                        restaurant_id=restaurants[r.restaurant].id,
                        source_system="synthetic",
                        external_id=r.id,
                        rating=r.rating,
                        content=r.content,
                        reviewed_at=datetime(2026, 1, 1, tzinfo=UTC),
                    )
                    for r in reviews
                ]
            )
            await unit.commit()

        await provider.embed_question("aquecimento")  # load time is not generation time
        started = time.perf_counter()
        generate = GenerateEmbeddingsUseCase(uow, provider)
        generated = 0
        for restaurant in restaurants.values():
            result = await generate.execute(restaurant_id=restaurant.id, limit=500)
            generated += result.generated
        print(f"{generated} vetores gerados em {time.perf_counter() - started:.1f} s.")

        search = SearchReviewsUseCase(uow, provider)
        rankings: dict[tuple[str, Method], Ranking] = {}
        for question in questions:
            restaurant_id = restaurants[question.restaurant].id
            found = await search.execute(
                restaurant_id=restaurant_id, question=question.question, limit=TOP
            )
            rankings[question.id, "semantic"] = [
                (hit.review.external_id, hit.similarity) for hit in found.hits
            ]
            async with factory() as session:
                rankings[question.id, "text"] = await text_search(
                    session, restaurant_id, question.question
                )
        return rankings
    finally:
        provider.close()
        async with factory() as session:
            ids = [restaurant.id for restaurant in restaurants.values()]
            await session.execute(delete(RestaurantModel).where(RestaurantModel.id.in_(ids)))
            await session.commit()
        await engine.dispose()


def main() -> int:
    """Command-line entry point."""
    if LABELS_PATH.exists():
        print(f"{LABELS_PATH.name} já existe e pode ter rótulos. Nada foi feito.", file=sys.stderr)
        return 1
    url = os.environ.get("MESAIQ_TEST_DATABASE_URL", "")
    try:
        allowed = make_url(url).database == "mesaiq_test"
    except ArgumentError:
        allowed = False
    if not allowed:
        print("MESAIQ_TEST_DATABASE_URL deve apontar para o banco mesaiq_test.", file=sys.stderr)
        return 1
    reviews, questions = SearchReview.load(REVIEWS_PATH), Question.load(QUESTIONS_PATH)
    rankings = asyncio.run(run_searches(url, reviews, questions))
    items, origins = build_pool(questions, {r.id: r.content for r in reviews}, rankings)
    save(ORIGIN_PATH, origins)
    save(LABELS_PATH, items)
    print(f"{len(items)} itens para rotular em {LABELS_PATH.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
