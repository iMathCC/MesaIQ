"""Vector generation and search against real PostgreSQL (mesaiq_test), with a fake model."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx
import pytest
from evals.search.pool import text_search
from pydantic import SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from mesaiq.api.dependencies import get_embedding_provider, get_uow_factory
from mesaiq.application.dtos.embeddings import EmbeddingModel, ReviewVector
from mesaiq.application.ports.embedding_provider import EmbeddingProviderError
from mesaiq.application.use_cases.generate_embeddings import GenerateEmbeddingsUseCase
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.application.use_cases.search_reviews import SearchReviewsUseCase
from mesaiq.config import Settings
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.entities.review import Review
from mesaiq.infrastructure.database.models import Restaurant as RestaurantModel
from mesaiq.infrastructure.database.models import Review as ReviewModel
from mesaiq.infrastructure.database.models import ReviewEmbedding
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from mesaiq.main import create_app
from tests.database_guard import validate_test_database_url
from tests.embedding_fakes import FakeEmbeddingProvider, fake_vector

pytestmark = pytest.mark.integration

QUESTION = "a pizza chegou fria"


class Env:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self.factory = async_sessionmaker(bind=engine, expire_on_commit=False)
        self.restaurant_ids: list[UUID] = []

    def uow(self) -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(self.factory)

    async def restaurant(self, *contents: str) -> UUID:
        restaurant = Restaurant(name="Busca")
        self.restaurant_ids.append(restaurant.id)
        async with self.uow() as uow:
            await uow.restaurants.create(restaurant)
            await uow.reviews.insert_many_if_not_exists(
                [
                    Review(
                        restaurant_id=restaurant.id,
                        source_system="google",
                        external_id=f"r{index}",
                        rating=3,
                        content=content,
                        reviewed_at=datetime(2026, 1, 1, tzinfo=UTC),
                    )
                    for index, content in enumerate(contents)
                ]
            )
            await uow.commit()
        return restaurant.id

    async def generate(
        self, restaurant_id: UUID, provider: FakeEmbeddingProvider, limit: int = 100
    ) -> tuple[int, int]:
        use_case = GenerateEmbeddingsUseCase(self.uow, provider, batch_size=2)
        result = await use_case.execute(restaurant_id=restaurant_id, limit=limit)
        return result.generated, result.pending

    async def search(
        self, restaurant_id: UUID, provider: FakeEmbeddingProvider, limit: int = 20
    ) -> tuple[list[str], int]:
        result = await SearchReviewsUseCase(self.uow, provider).execute(
            restaurant_id=restaurant_id, question=QUESTION, limit=limit
        )
        similarities = [hit.similarity for hit in result.hits]
        assert similarities == sorted(similarities, reverse=True)
        assert all(hit.review.restaurant_id == restaurant_id for hit in result.hits)
        return [hit.review.content for hit in result.hits], result.pending

    async def stored(self, restaurant_id: UUID) -> list[str]:
        """Revision of every stored vector of the restaurant."""
        async with self.factory() as session:
            stmt = (
                select(ReviewEmbedding.model_revision)
                .join(ReviewModel, ReviewModel.id == ReviewEmbedding.review_id)
                .where(ReviewModel.restaurant_id == restaurant_id)
            )
            return list((await session.execute(stmt)).scalars())


@pytest.fixture
async def env() -> AsyncIterator[Env]:
    url = validate_test_database_url(os.environ.get("MESAIQ_TEST_DATABASE_URL"))
    engine = create_async_engine(url)
    environment = Env(engine)
    try:
        yield environment
    finally:
        async with environment.factory() as session:
            await session.execute(
                delete(RestaurantModel).where(RestaurantModel.id.in_(environment.restaurant_ids))
            )
            await session.commit()
        await engine.dispose()


async def test_search_never_returns_another_restaurant(env: Env) -> None:
    provider = FakeEmbeddingProvider()
    mine = await env.restaurant("ambiente agradável", "a pizza estava boa")
    # Better matches than anything above, enough of them to fill every place.
    other = await env.restaurant(*[QUESTION] * 25)
    await env.generate(mine, provider)
    await env.generate(other, provider)

    assert await env.search(mine, provider, limit=1) == (["a pizza estava boa"], 0)
    assert await env.search(mine, provider) == (["a pizza estava boa", "ambiente agradável"], 0)
    found, _ = await env.search(other, provider)
    assert found == [QUESTION] * 20


async def test_generation_only_touches_its_restaurant(env: Env) -> None:
    mine, other = await env.restaurant("a", "b"), await env.restaurant("c")
    assert await env.generate(mine, FakeEmbeddingProvider()) == (2, 0)
    assert await env.stored(other) == []


async def test_vectors_of_another_revision_are_ignored_and_replaced(env: Env) -> None:
    old, new = FakeEmbeddingProvider("old"), FakeEmbeddingProvider("new")
    restaurant_id = await env.restaurant(QUESTION, "ambiente", "preço")
    await env.generate(restaurant_id, old)

    assert await env.search(restaurant_id, new) == ([], 3)
    assert await env.generate(restaurant_id, new, limit=2) == (2, 1)
    assert sorted(await env.stored(restaurant_id)) == ["new", "new", "old"]
    assert await env.generate(restaurant_id, new) == (1, 0)
    assert await env.stored(restaurant_id) == ["new"] * 3
    assert len((await env.search(restaurant_id, new))[0]) == 3
    assert await env.search(restaurant_id, old) == ([], 3)


async def test_another_model_with_the_same_revision_is_ignored(env: Env) -> None:
    provider = FakeEmbeddingProvider()
    restaurant_id = await env.restaurant(QUESTION)
    await env.generate(restaurant_id, provider)
    provider.model = EmbeddingModel(name="other", revision=provider.model.revision)
    assert await env.search(restaurant_id, provider) == ([], 1)


async def test_generation_resumes_after_a_failure(env: Env) -> None:
    calls = 0

    async def fail_on_second_batch() -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise EmbeddingProviderError("boom")

    contents = [f"avaliação {i}" for i in range(5)]
    restaurant_id = await env.restaurant(*contents)
    broken = FakeEmbeddingProvider(before_reviews=fail_on_second_batch)
    with pytest.raises(EmbeddingProviderError):
        await env.generate(restaurant_id, broken)
    assert len(await env.stored(restaurant_id)) == 2

    healthy = FakeEmbeddingProvider()
    assert await env.generate(restaurant_id, healthy) == (3, 0)
    # Nothing is computed twice, and nothing is left out.
    done, resumed = broken.batches[0], [text for batch in healthy.batches for text in batch]
    assert sorted(done + resumed) == contents
    assert await env.generate(restaurant_id, healthy) == (0, 0)


async def test_simultaneous_runs_store_each_vector_once(env: Env) -> None:
    restaurant_id = await env.restaurant(*(f"avaliação {i}" for i in range(7)))
    runs = 4
    barrier = asyncio.Barrier(runs)
    waited: set[object] = set()

    async def meet_on_first_batch() -> None:
        # All runs hold the same batch, still unsaved, before any of them can save.
        task = asyncio.current_task()
        if task not in waited:
            waited.add(task)
            await barrier.wait()

    providers = [FakeEmbeddingProvider(before_reviews=meet_on_first_batch) for _ in range(runs)]
    async with asyncio.timeout(20):
        results = await asyncio.gather(*(env.generate(restaurant_id, p) for p in providers))

    assert all(p.batches[0] == providers[0].batches[0] for p in providers)
    assert sum(generated for generated, _ in results) == 7
    assert [pending for _, pending in results] == [0] * runs
    assert await env.stored(restaurant_id) == ["r1"] * 7


async def test_saving_the_same_reviews_in_opposite_orders_does_not_deadlock(env: Env) -> None:
    provider = FakeEmbeddingProvider()
    restaurant_id = await env.restaurant(*(f"avaliação {i}" for i in range(50)))
    async with env.uow() as uow:
        pending = await uow.embeddings.list_pending(
            restaurant_id=restaurant_id, model=provider.model, limit=50
        )
    vectors = [ReviewVector(p.review_id, fake_vector(p.content)) for p in pending]

    async def save(items: list[ReviewVector]) -> int:
        async with env.uow() as uow:
            written = await uow.embeddings.save_many(vectors=items, model=provider.model)
            await uow.commit()
        return written

    async with asyncio.timeout(20):
        written = await asyncio.gather(*(save(vectors[:: (-1) ** i]) for i in range(8)))
    assert sum(written) == 50


async def test_no_connection_is_held_while_the_model_runs(env: Env) -> None:
    held: list[int] = []

    async def observe() -> None:
        held.append(env.engine.pool.checkedout())  # type: ignore[attr-defined]

    restaurant_id = await env.restaurant("a", "b", "c")
    await env.generate(restaurant_id, FakeEmbeddingProvider(before_reviews=observe))
    assert held == [0, 0]


async def test_unknown_restaurant(env: Env) -> None:
    provider = FakeEmbeddingProvider()
    with pytest.raises(RestaurantNotFoundError):
        await env.generate(uuid4(), provider)
    with pytest.raises(RestaurantNotFoundError):
        await env.search(uuid4(), provider)


async def test_restaurant_without_vectors(env: Env) -> None:
    provider = FakeEmbeddingProvider()
    assert await env.search(await env.restaurant(), provider) == ([], 0)
    assert await env.search(await env.restaurant("a", "b"), provider) == ([], 2)


async def test_text_search_of_the_evaluation(env: Env) -> None:
    """Terms combined with OR, by Portuguese stem, most relevant first, one restaurant."""
    mine = await env.restaurant("Pizzas frias", "ambiente bonito", "a pizza estava boa")
    await env.restaurant("pizza fria pizza fria")

    async def found(question: str, limit: int = 5) -> list[str]:
        async with env.factory() as session:
            return [item for item, _ in await text_search(session, mine, question, limit)]

    assert await found("A pizza chega fria?") == ["r0", "r2"]
    assert await found("A pizza chega fria?", limit=1) == ["r0"]
    assert await found("estacionamento") == []
    assert await found("de o a") == []
    assert await found("pizza' | ! & (") == ["r0", "r2"]


async def test_deleting_a_review_deletes_its_vector(env: Env) -> None:
    restaurant_id = await env.restaurant("a")
    await env.generate(restaurant_id, FakeEmbeddingProvider())
    async with env.factory() as session:
        review_id = (
            await session.execute(
                select(ReviewModel.id).where(ReviewModel.restaurant_id == restaurant_id)
            )
        ).scalar_one()
        await session.execute(delete(ReviewModel).where(ReviewModel.id == review_id))
        await session.commit()
        left = await session.execute(
            select(func.count())
            .select_from(ReviewEmbedding)
            .where(ReviewEmbedding.review_id == review_id)
        )
        assert left.scalar_one() == 0


async def test_routes_end_to_end_without_logging_the_question(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    restaurant_id = await env.restaurant("a pizza estava boa", "ambiente agradável")
    app = create_app(
        Settings(  # type: ignore[call-arg]
            _env_file=None, database_url=SecretStr("postgresql+asyncpg://unused/unused")
        )
    )
    app.dependency_overrides[get_uow_factory] = lambda: env.uow
    app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider
    base = f"/api/v1/restaurants/{restaurant_id}"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        generated = await client.post(f"{base}/embeddings/generate", params={"limit": 1})
        assert (generated.status_code, generated.json()) == (200, {"generated": 1, "pending": 1})
        generated = await client.post(f"{base}/embeddings/generate")
        assert generated.json() == {"generated": 1, "pending": 0}

        response = await client.post(
            f"{base}/reviews/search", json={"question": f" {QUESTION} ", "limit": 1}
        )
    assert response.status_code == 200
    body = response.json()
    assert body["pending"] == 0
    [item] = body["items"]
    assert set(item) == {
        "id",
        "source_system",
        "external_id",
        "rating",
        "content",
        "reviewed_at",
        "similarity",
    }
    assert item["content"] == "a pizza estava boa"
    assert 0 < item["similarity"] < 1
    assert QUESTION not in caplog.text
