"""Concurrent reservations of the same reviews (real PostgreSQL, mesaiq_test).

The race: a reservation chooses a review from a snapshot, and another one commits before
the first gets the row lock. SKIP LOCKED does not help, because the lock is already free.
"""

import asyncio
import os
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from mesaiq.application.dtos.analysis import (
    AnalysisConfig,
    AnalysisResult,
    AspectResult,
    ProcessPendingResult,
    ReservedAnalysis,
    StopReason,
)
from mesaiq.application.ports.llm_provider import LLMProviderError, LLMRefusedError
from mesaiq.application.use_cases.process_pending_reviews import ProcessPendingReviewsUseCase
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.entities.review import Review
from mesaiq.domain.entities.review_analysis import ReviewAnalysis
from mesaiq.domain.enums import AnalysisStatus, AspectCategory, Sentiment
from mesaiq.infrastructure.database.models import Restaurant as RestaurantModel
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from tests.database_guard import validate_test_database_url
from tests.missing_statistics import SEARCH_PATH, loaded_schema

pytestmark = pytest.mark.integration

CONFIG = AnalysisConfig("gemini", "m1", "v1")
TIMEOUT_SECONDS = 20


class Env:
    def __init__(self, engine: AsyncEngine, connect_args: dict[str, Any] | None = None) -> None:
        self.engine = engine
        self.connect_args = connect_args or {}
        self.factory = async_sessionmaker(bind=engine, expire_on_commit=False)
        self.restaurant = Restaurant(name="Disputa")

    async def add_reviews(self, count: int) -> list[Review]:
        reviews = [
            Review(
                restaurant_id=self.restaurant.id,
                source_system="google",
                external_id=f"r{index}",
                rating=4,
                content=f"Boa comida {index}",
                reviewed_at=datetime(2026, 1, 1, index, tzinfo=UTC),
            )
            for index in range(count)
        ]
        async with SqlAlchemyUnitOfWork(self.factory) as uow:
            await uow.reviews.insert_many_if_not_exists(reviews)
            await uow.commit()
        return reviews

    async def reserve(
        self, max_attempts: int = 3, factory: async_sessionmaker[AsyncSession] | None = None
    ) -> ReservedAnalysis | None:
        async with SqlAlchemyUnitOfWork(factory or self.factory) as uow:
            reserved = await uow.analyses.reserve_next(
                restaurant_id=self.restaurant.id,
                config=CONFIG,
                max_attempts=max_attempts,
                attempt_id=uuid4(),
                now=datetime.now(UTC),
            )
            await uow.commit()
        return reserved

    async def reserve_and_fail(self, max_attempts: int = 3) -> ReservedAnalysis:
        reserved = await self.reserve(max_attempts)
        assert reserved is not None
        async with SqlAlchemyUnitOfWork(self.factory) as uow:
            assert await uow.analyses.fail(
                analysis_id=reserved.analysis_id,
                attempt_id=reserved.attempt_id,
                error_summary="falhou",
                finished_at=datetime.now(UTC),
            )
            await uow.commit()
        return reserved

    async def analysis(self, review_id: UUID) -> ReviewAnalysis:
        async with SqlAlchemyUnitOfWork(self.factory) as uow:
            analysis = await uow.analyses.get_current(review_id=review_id, config=CONFIG)
        assert analysis is not None
        return analysis

    async def reserve_with_stale_snapshot(
        self, meanwhile: Callable[[], Awaitable[Any]], max_attempts: int = 3
    ) -> ReservedAnalysis | None:
        """Run ``meanwhile`` after a reservation took its snapshot and before its row lock.

        The first query of the reservation waits for an advisory lock while it filters the
        rows, which happens after the snapshot and before FOR UPDATE.
        """
        key = uuid4().int % 2**31
        engine = create_async_engine(self.engine.url, connect_args=self.connect_args)
        paused = False

        @event.listens_for(engine.sync_engine, "before_cursor_execute", retval=True)
        def pause_first_choice(
            _conn: Any, _cursor: Any, statement: str, parameters: Any, *_: Any
        ) -> tuple[str, Any]:
            nonlocal paused
            if not paused and "FOR UPDATE" in statement:
                paused = True
                wait = f"\nWHERE pg_advisory_xact_lock({key}) IS NOT NULL AND "
                assert statement.count("\nWHERE ") == 1
                statement = statement.replace("\nWHERE ", wait)
            return statement, parameters

        try:
            async with self.factory() as gate:
                await gate.execute(text("SELECT pg_advisory_lock(:key)"), {"key": key})
                task = asyncio.create_task(
                    self.reserve(max_attempts, async_sessionmaker(bind=engine))
                )
                try:
                    await self._wait_until_blocked(key, task)
                    await meanwhile()
                finally:
                    await gate.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
                return await asyncio.wait_for(task, TIMEOUT_SECONDS)
        finally:
            await engine.dispose()

    async def _wait_until_blocked(self, key: int, task: "asyncio.Task[Any]") -> None:
        stmt = text(
            "SELECT count(*) FROM pg_locks "
            "WHERE locktype = 'advisory' AND objid = :key AND NOT granted"
        )
        async with asyncio.timeout(TIMEOUT_SECONDS), self.factory() as session:
            while (await session.execute(stmt, {"key": key})).scalar_one() == 0:
                assert not task.done(), "the reservation did not wait"
                await asyncio.sleep(0.01)


@pytest.fixture(params=["usual", "without-statistics"])
async def env(request: pytest.FixtureRequest) -> AsyncIterator[Env]:
    """Every race runs twice: on the usual tables, and right after a big load."""
    url = validate_test_database_url(os.getenv("MESAIQ_TEST_DATABASE_URL"))
    if request.param == "usual":
        async with _environment(Env(create_async_engine(url))) as environment:
            yield environment
    else:
        async with loaded_schema(url) as engine, _environment(Env(engine, SEARCH_PATH)) as found:
            yield found


@asynccontextmanager
async def _environment(environment: Env) -> AsyncIterator[Env]:
    async with SqlAlchemyUnitOfWork(environment.factory) as uow:
        await uow.restaurants.create(environment.restaurant)
        await uow.commit()
    try:
        yield environment
    finally:
        async with environment.factory() as session:
            await session.execute(
                delete(RestaurantModel).where(RestaurantModel.id == environment.restaurant.id)
            )
            await session.commit()
        await environment.engine.dispose()


@pytest.mark.parametrize("previous_failure", [False, True], ids=["first-analysis", "failed"])
async def test_review_reserved_meanwhile_is_skipped_for_the_next_one(
    env: Env, previous_failure: bool
) -> None:
    contested, other = await env.add_reviews(2)
    if previous_failure:
        await env.reserve_and_fail()
    winner: list[ReservedAnalysis | None] = []

    async def reserve_first() -> None:
        winner.append(await env.reserve())

    loser = await env.reserve_with_stale_snapshot(reserve_first)

    assert winner[0] is not None and loser is not None
    assert (winner[0].review_id, loser.review_id) == (contested.id, other.id)
    analysis = await env.analysis(contested.id)
    assert analysis.status == AnalysisStatus.PROCESSING
    assert analysis.attempt_id == winner[0].attempt_id
    assert analysis.attempt_count == (2 if previous_failure else 1)


async def test_nothing_is_reserved_when_the_only_review_was_taken(env: Env) -> None:
    await env.add_reviews(1)
    assert await env.reserve_with_stale_snapshot(env.reserve) is None


async def test_attempts_made_meanwhile_count_toward_the_limit(env: Env) -> None:
    (review,) = await env.add_reviews(1)
    await env.reserve_and_fail(max_attempts=2)

    async def use_last_attempt() -> None:
        await env.reserve_and_fail(max_attempts=2)

    assert await env.reserve_with_stale_snapshot(use_last_attempt, max_attempts=2) is None
    analysis = await env.analysis(review.id)
    assert (analysis.status, analysis.attempt_count) == (AnalysisStatus.FAILED, 2)


async def test_review_that_failed_meanwhile_is_reserved_with_the_current_count(env: Env) -> None:
    (review,) = await env.add_reviews(1)

    reserved = await env.reserve_with_stale_snapshot(env.reserve_and_fail)

    assert reserved is not None
    assert (reserved.review_id, reserved.attempt_count) == (review.id, 2)
    analysis = await env.analysis(review.id)
    assert (analysis.attempt_id, analysis.attempt_count) == (reserved.attempt_id, 2)


async def test_simultaneous_runs_analyze_each_review_once(env: Env) -> None:
    runs, total, already_failed = 8, 24, 12
    reviews = await env.add_reviews(total)
    failed_ids = [
        (await env.reserve_and_fail(max_attempts=1)).review_id for _ in range(already_failed)
    ]
    assert len(set(failed_ids)) == already_failed
    calls: Counter[str] = Counter()

    class CountingLLM:
        async def analyze_review(self, content: str) -> AnalysisResult:
            calls[content] += 1
            return AnalysisResult(
                overall_sentiment=Sentiment.POSITIVE,
                summary="Gostou.",
                aspects=[
                    AspectResult(
                        category=AspectCategory.FOOD_QUALITY,
                        sentiment=Sentiment.POSITIVE,
                        evidence="comida",
                    )
                ],
            )

    use_case = ProcessPendingReviewsUseCase(
        uow_factory=lambda: SqlAlchemyUnitOfWork(env.factory),
        llm=CountingLLM(),
        config=CONFIG,
        max_attempts=3,
        processing_timeout_seconds=300,
    )
    async with asyncio.timeout(TIMEOUT_SECONDS):
        results = await asyncio.gather(
            *(use_case.execute(restaurant_id=env.restaurant.id, limit=100) for _ in range(runs))
        )

    assert calls == {review.content: 1 for review in reviews}
    assert sum(r.completed for r in results) == total
    assert sum(r.failed + r.discarded for r in results) == 0
    for review in reviews:
        analysis = await env.analysis(review.id)
        assert analysis.status == AnalysisStatus.COMPLETED
        assert analysis.attempt_count == (2 if review.id in failed_ids else 1)


# --- refusal by quota or key -----------------------------------------------------------


GOOD = AnalysisResult(overall_sentiment=Sentiment.POSITIVE, summary="Gostou.", aspects=[])
QUOTA = LLMRefusedError("Gemini API error (HTTP 429)", StopReason.QUOTA_EXCEEDED)
KEY = LLMRefusedError("Gemini API error (HTTP 403)", StopReason.INVALID_CREDENTIALS)


class ScriptedLLM:
    """Answers in order; ``before`` runs during the call, as something slow would allow."""

    def __init__(
        self,
        *script: AnalysisResult | Exception,
        before: Callable[[], Awaitable[Any]] | None = None,
    ) -> None:
        self.script = list(script)
        self.calls = 0
        self._before = before

    async def analyze_review(self, content: str) -> AnalysisResult:
        self.calls += 1
        if self._before:
            await self._before()
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


async def run(env: Env, llm: ScriptedLLM, limit: int = 100) -> ProcessPendingResult:
    use_case = ProcessPendingReviewsUseCase(
        uow_factory=lambda: SqlAlchemyUnitOfWork(env.factory),
        llm=llm,
        config=CONFIG,
        max_attempts=3,
        processing_timeout_seconds=300,
    )
    async with asyncio.timeout(TIMEOUT_SECONDS):
        return await use_case.execute(restaurant_id=env.restaurant.id, limit=limit)


async def states(env: Env) -> list[tuple[str, int]]:
    """Status and attempts of every analysis that exists, in the order of the reviews."""
    async with env.factory() as session:
        rows = await session.execute(
            text(
                "SELECT a.status, a.attempt_count FROM review_analyses a "
                "JOIN reviews r ON r.id = a.review_id WHERE r.restaurant_id = :id "
                "ORDER BY r.reviewed_at"
            ),
            {"id": env.restaurant.id},
        )
        return [(row.status, row.attempt_count) for row in rows]


@pytest.mark.parametrize("refusal", [QUOTA, KEY], ids=["quota", "key"])
async def test_refusal_stops_the_run_without_spending_attempts(
    env: Env, refusal: LLMRefusedError
) -> None:
    reviews = await env.add_reviews(5)
    llm = ScriptedLLM(GOOD, LLMProviderError("HTTP 503"), refusal)

    result = await run(env, llm)

    assert llm.calls == 3
    assert (result.reserved, result.completed, result.failed) == (3, 1, 1)
    assert (result.released, result.discarded) == (1, 0)
    assert result.stop_reason == refusal.reason
    # The isolated failure costs an attempt; the refused one does not; two were not touched.
    assert await states(env) == [("COMPLETED", 1), ("FAILED", 1), ("PENDING", 0)]
    released = await env.analysis(reviews[2].id)
    assert (released.attempt_id, released.started_at) == (None, None)
    assert released.error_summary == str(refusal)

    after = await run(env, ScriptedLLM(GOOD, GOOD, GOOD, GOOD))
    assert (after.completed, after.stop_reason) == (4, None)
    assert await states(env) == [("COMPLETED", n) for n in (1, 2, 1, 1, 1)]


async def test_repeated_refusals_never_exhaust_the_attempts(env: Env) -> None:
    await env.add_reviews(1)
    await env.reserve_and_fail()
    await env.reserve_and_fail()  # one attempt left of three
    for _ in range(4):
        assert (await run(env, ScriptedLLM(QUOTA))).released == 1
        assert await states(env) == [("PENDING", 2)]
    assert (await run(env, ScriptedLLM(GOOD))).completed == 1
    assert await states(env) == [("COMPLETED", 3)]


async def test_refusal_never_undoes_the_reservation_of_another_attempt(env: Env) -> None:
    (review,) = await env.add_reviews(1)
    newer: list[ReservedAnalysis | None] = []

    async def lose_the_reservation() -> None:
        async with env.factory() as session:  # as the recovery of abandoned analyses does
            await session.execute(
                text("UPDATE review_analyses SET status = 'FAILED' WHERE review_id = :id"),
                {"id": review.id},
            )
            await session.commit()
        newer.append(await env.reserve())

    result = await run(env, ScriptedLLM(QUOTA, before=lose_the_reservation))

    assert (result.released, result.discarded) == (0, 1)
    assert result.stop_reason == StopReason.QUOTA_EXCEEDED
    analysis = await env.analysis(review.id)
    assert newer[0] is not None and analysis.attempt_id == newer[0].attempt_id
    assert (analysis.status, analysis.attempt_count) == (AnalysisStatus.PROCESSING, 2)


async def test_a_late_result_does_not_replace_the_reservation_of_another_attempt(env: Env) -> None:
    (review,) = await env.add_reviews(1)
    newer: list[ReservedAnalysis | None] = []

    async def lose_the_reservation() -> None:
        async with env.factory() as session:
            await session.execute(
                text("UPDATE review_analyses SET status = 'FAILED' WHERE review_id = :id"),
                {"id": review.id},
            )
            await session.commit()
        newer.append(await env.reserve())

    result = await run(env, ScriptedLLM(GOOD, before=lose_the_reservation), limit=1)

    assert (result.completed, result.discarded) == (0, 1)
    analysis = await env.analysis(review.id)
    assert newer[0] is not None and analysis.attempt_id == newer[0].attempt_id
    assert (analysis.status, analysis.summary) == (AnalysisStatus.PROCESSING, None)


async def test_two_simultaneous_runs_refused_at_the_same_time(env: Env) -> None:
    await env.add_reviews(6)
    together = asyncio.Barrier(2)
    llms = [ScriptedLLM(QUOTA, before=together.wait) for _ in range(2)]

    results = await asyncio.gather(*(run(env, llm) for llm in llms))

    # Each had its own review in progress, made one call and gave it back.
    assert [llm.calls for llm in llms] == [1, 1]
    assert [r.released for r in results] == [1, 1]
    assert {r.stop_reason for r in results} == {StopReason.QUOTA_EXCEEDED}
    assert await states(env) == [("PENDING", 0), ("PENDING", 0)]


async def test_a_refused_run_does_not_disturb_the_other(env: Env) -> None:
    await env.add_reviews(4)
    together = asyncio.Barrier(2)
    started = False

    async def first_call_together() -> None:
        nonlocal started
        if not started:
            started = together.n_waiting == 1
            await together.wait()

    refused, working = await asyncio.gather(
        run(env, ScriptedLLM(QUOTA, before=first_call_together)),
        run(env, ScriptedLLM(*[GOOD] * 4, before=first_call_together)),
    )

    assert (refused.released, refused.completed) == (1, 0)
    assert working.stop_reason is None and working.failed == working.discarded == 0
    # What the other run did not reach is still pending; nothing is lost or repeated.
    left = await run(env, ScriptedLLM(*[GOOD] * 4))
    assert working.completed + left.completed == 4
    assert await states(env) == [("COMPLETED", 1)] * 4
