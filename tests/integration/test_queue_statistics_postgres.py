"""The queue of analyses and the list of reviews when PostgreSQL has no statistics.

Races are in test_reservation_race_postgres.py, which also runs on these tables.
"""

import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from mesaiq.application.dtos.analysis import ReservedAnalysis
from mesaiq.infrastructure.database.repositories.analysis_repository import (
    SqlAlchemyAnalysisRepository,
)
from mesaiq.infrastructure.database.repositories.review_repository import (
    SqlAlchemyReviewRepository,
)
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from tests.database_guard import validate_test_database_url
from tests.missing_statistics import (
    CONFIG,
    MINE,
    WatchedSession,
    compares_each_with_each,
    loaded_schema,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 30, tzinfo=UTC)
ATTEMPT = UUID(int=9)
MAX_ATTEMPTS = 3
REVIEWS = 2250  # of the restaurant, in the load


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    url = validate_test_database_url(os.environ.get("MESAIQ_TEST_DATABASE_URL"))
    async with loaded_schema(url) as created:
        yield created


def watched(
    engine: AsyncEngine, adjusted: bool
) -> tuple[async_sessionmaker[AsyncSession], list[dict[str, Any]]]:
    plans: list[dict[str, Any]] = []
    session_class = type("Session", (WatchedSession,), {"plans": plans, "adjusted": adjusted})
    return async_sessionmaker(engine, class_=session_class, expire_on_commit=False), plans


@dataclass
class Queue:
    """All the reviews are analyzed, except the oldest ones named here, by position."""

    states: dict[int, tuple[str, int] | None] = field(default_factory=dict)  # None: no analysis
    excluded: tuple[int, ...] = ()
    expected: tuple[int, int] | None = None  # position and attempts


QUEUES = {
    "empty": Queue(),
    "without-analysis": Queue({1: None}, expected=(1, 1)),
    "pending": Queue({2: ("PENDING", 0)}, expected=(2, 1)),
    "oldest-first": Queue({3: ("PENDING", 0), 1: ("FAILED", 1), 2: None}, expected=(1, 2)),
    "failed-below-the-limit": Queue({0: ("FAILED", MAX_ATTEMPTS - 1)}, expected=(0, MAX_ATTEMPTS)),
    "failed-at-the-limit": Queue({0: ("FAILED", MAX_ATTEMPTS)}),
    "processing": Queue({0: ("PROCESSING", 1)}),
    "processing-then-pending": Queue({0: ("PROCESSING", 1), 4: ("PENDING", 1)}, expected=(4, 2)),
    "excluded": Queue({0: ("PENDING", 0), 1: None, 2: None}, excluded=(0, 1), expected=(2, 1)),
    "all-excluded": Queue({0: ("PENDING", 0), 1: None}, excluded=(0, 1)),
}


async def _oldest(session: AsyncSession, count: int) -> list[UUID]:
    query = "SELECT id FROM reviews WHERE restaurant_id = :id ORDER BY reviewed_at, id LIMIT :count"
    return list((await session.execute(text(query), {"id": MINE, "count": count})).scalars())


async def _prepare(session: AsyncSession, queue: Queue) -> list[UUID]:
    await session.execute(text("DELETE FROM review_analyses"))
    await session.execute(
        text(
            "INSERT INTO review_analyses "
            "(id, review_id, provider_name, model_name, prompt_version, status, attempt_count) "
            "SELECT gen_random_uuid(), id, :provider, :model, :prompt, 'COMPLETED', 1 FROM reviews"
        ),
        {
            "provider": CONFIG.provider_name,
            "model": CONFIG.model_name,
            "prompt": CONFIG.prompt_version,
        },
    )
    ids = await _oldest(session, 5)
    for position, state in queue.states.items():
        if state is None:
            query = "DELETE FROM review_analyses WHERE review_id = :id"
            await session.execute(text(query), {"id": ids[position]})
        else:
            query = (
                "UPDATE review_analyses SET status = :status, attempt_count = :count "
                "WHERE review_id = :id"
            )
            values = {"status": state[0], "count": state[1], "id": ids[position]}
            await session.execute(text(query), values)
    return ids


@pytest.mark.parametrize("queue", QUEUES.values(), ids=QUEUES)
async def test_the_queue_chooses_the_same_review(engine: AsyncEngine, queue: Queue) -> None:
    found: dict[bool, ReservedAnalysis | None] = {}
    for adjusted in (False, True):
        sessions, plans = watched(engine, adjusted)
        async with sessions() as session:  # never committed: both start from the same tables
            ids = await _prepare(session, queue)
            reserved = await SqlAlchemyAnalysisRepository(session).reserve_next(
                restaurant_id=MINE,
                config=CONFIG,
                max_attempts=MAX_ATTEMPTS,
                attempt_id=ATTEMPT,
                now=NOW,
                exclude_review_ids=frozenset(ids[position] for position in queue.excluded),
            )
            isolation = await session.scalar(text("SHOW transaction_isolation"))
            await session.rollback()
        assert isolation == "read committed"
        # The new row gets a random id.
        found[adjusted] = reserved and replace(reserved, analysis_id=UUID(int=0))
        (choice,) = [plan for plan in plans if "LockRows" in str(plan)]
        assert compares_each_with_each(choice) is not adjusted

    assert found[True] == found[False]
    reserved = found[True]
    if queue.expected is None:
        assert reserved is None
    else:
        assert reserved is not None
        position, attempts = queue.expected
        assert (reserved.review_id, reserved.attempt_count) == (ids[position], attempts)


@pytest.mark.parametrize(
    ("offset", "size"),
    [(0, 100), (REVIEWS - 50, 50), (REVIEWS, 0)],
    ids=["first", "last", "beyond-the-last"],
)
async def test_the_list_has_the_same_page(engine: AsyncEngine, offset: int, size: int) -> None:
    pages = {}
    for adjusted in (False, True):
        sessions, plans = watched(engine, adjusted)
        async with sessions() as session:
            pages[adjusted] = await SqlAlchemyReviewRepository(session).list_with_analysis(
                restaurant_id=MINE, config=CONFIG, limit=100, offset=offset
            )
        (plan,) = plans
        assert compares_each_with_each(plan) is not adjusted

    assert pages[True] == pages[False]
    async with async_sessionmaker(engine)() as session:
        newest_first = (await _oldest(session, REVIEWS + 1))[::-1]
    assert len(newest_first) == REVIEWS
    assert [item.review.id for item in pages[True]] == newest_first[offset : offset + 100]
    assert len(pages[True]) == size
    if size:
        assert {item.analysis is None for item in pages[True]} == {True, False}


@pytest.mark.parametrize("ending", ["commit", "rollback"])
@pytest.mark.parametrize("what", ["queue", "list"])
async def test_the_adjustment_ends_with_the_transaction(
    engine: AsyncEngine, what: str, ending: str
) -> None:
    state = text("SELECT current_setting('enable_nestloop'), pg_backend_pid()")
    async with SqlAlchemyUnitOfWork(async_sessionmaker(engine)) as uow:
        if what == "queue":
            reserved = await uow.analyses.reserve_next(
                restaurant_id=MINE,
                config=CONFIG,
                max_attempts=MAX_ATTEMPTS,
                attempt_id=ATTEMPT,
                now=NOW,
            )
            assert reserved is not None
        else:
            await uow.reviews.list_with_analysis(
                restaurant_id=MINE, config=CONFIG, limit=20, offset=0
            )
        assert uow._session is not None
        during, first = (await uow._session.execute(state)).one()
        await getattr(uow, ending)()
        after, second = (await uow._session.execute(state)).one()
    assert (during, after) == ("off", "on")
    assert first == second
