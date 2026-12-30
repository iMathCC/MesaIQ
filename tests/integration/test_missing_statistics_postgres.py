"""Report and statistics right after a big load, when PostgreSQL knows nothing of the tables.

The tables are temporary copies in mesaiq_test: autovacuum never analyzes those, so the plans do
not depend on when a test runs, and the other tests do not see them.
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from mesaiq.application.dtos.answers import Period
from mesaiq.application.use_cases.get_priorities import (
    GetPrioritiesUseCase,
    ListReportMonthsUseCase,
)
from mesaiq.config import Settings
from mesaiq.infrastructure.database.read_only import create_read_only_engine
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from tests.database_guard import validate_test_database_url
from tests.embedding_fakes import FakeEmbeddingProvider
from tests.integration.test_answers_postgres import _environment
from tests.integration.test_mcp_postgres import call, connect
from tests.mcp_helpers import restricted_user
from tests.missing_statistics import (
    CONFIG,
    LOAD,
    MINE,
    TABLES,
    WatchedSession,
    compares_each_with_each,
)

pytestmark = pytest.mark.integration

MODEL = FakeEmbeddingProvider().model


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    """One connection, which owns the temporary tables and takes them with it."""
    url = validate_test_database_url(os.environ.get("MESAIQ_TEST_DATABASE_URL"))
    created = create_async_engine(url, pool_size=1, max_overflow=0)
    try:
        async with created.begin() as connection:
            for table in TABLES:
                await connection.exec_driver_sql(
                    f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL)"
                )
            for statement in LOAD:
                await connection.exec_driver_sql(statement)
        yield created
    finally:
        await created.dispose()


async def results(engine: AsyncEngine, *, adjusted: bool) -> tuple[list[Any], list[dict[str, Any]]]:
    """Everything that the report and the statistics return, and the plan of each query."""
    plans: list[dict[str, Any]] = []
    session_class = type("Session", (WatchedSession,), {"plans": plans, "adjusted": adjusted})
    sessions: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine, class_=session_class, expire_on_commit=False
    )

    def uow() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(sessions)

    found: list[Any] = [
        await ListReportMonthsUseCase(uow, CONFIG).execute(restaurant_id=MINE),
        await GetPrioritiesUseCase(uow, CONFIG).execute(restaurant_id=MINE, evidence_limit=20),
    ]
    async with uow() as work:
        found.append(
            await work.statistics.review_statistics(
                restaurant_id=MINE, config=CONFIG, period=Period()
            )
        )
    async with uow() as work:
        found.append(
            await work.statistics.top_issues(
                restaurant_id=MINE, config=CONFIG, period=Period(), limit=5
            )
        )
    async with uow() as work:
        found.append(await work.statistics.coverage(restaurant_id=MINE, config=CONFIG, model=MODEL))
    return found, plans


async def test_the_adjustment_changes_the_plans_and_not_the_results(engine: AsyncEngine) -> None:
    before, plans_before = await results(engine, adjusted=False)
    after, plans_after = await results(engine, adjusted=True)

    assert after == before
    _, report, metrics, issues, coverage = after
    assert (metrics.reviews, metrics.analyzed) == (2250, 1650)
    assert (coverage.reviews, coverage.without_analysis) == (2250, 600)
    assert len(issues.issues) == 5 and issues.analyzed == 1650
    assert len(report.priorities) == 4 and len(report.priorities[0].evidence) == 20

    # Months twice, two of criticisms, evidence, metrics, two of issues and coverage.
    assert len(plans_before) == len(plans_after) == 9
    # Without the adjustment the problem must show, or the test below would prove nothing.
    assert all(compares_each_with_each(plan) for plan in plans_before)
    assert not any(compares_each_with_each(plan) for plan in plans_after)
    async with engine.connect() as connection:
        analyzed = await connection.scalar(
            text("SELECT count(*) FROM pg_stats WHERE schemaname LIKE 'pg_temp%'")
        )
    assert analyzed == 0


@pytest.mark.parametrize("ending", ["commit", "rollback", "close"])
async def test_the_adjustment_ends_with_the_transaction(engine: AsyncEngine, ending: str) -> None:
    sessions = async_sessionmaker(engine)
    state = text("SELECT current_setting('enable_nestloop'), pg_backend_pid()")
    async with SqlAlchemyUnitOfWork(sessions) as uow:
        await uow.statistics.coverage(restaurant_id=MINE, config=CONFIG, model=MODEL)
        assert uow._session is not None
        during, first = (await uow._session.execute(state)).one()
        if ending != "close":
            await getattr(uow, ending)()
            assert (await uow._session.execute(state)).one() == ("on", first)
    async with sessions() as session:
        after, second = (await session.execute(state)).one()
    assert (during, after) == ("off", "on")
    assert first == second


async def test_the_adjustment_works_through_mcp(settings: Settings, tmp_path: Path) -> None:
    """The user with only SELECT, in READ ONLY transactions."""
    admin_url = validate_test_database_url(os.environ.get("MESAIQ_TEST_DATABASE_URL"))
    seen: list[tuple[str, ...]] = []

    def watch(
        connection: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool
    ) -> None:
        if "FROM reviews" not in statement:
            return
        state = connection.exec_driver_sql(
            "SELECT current_setting('enable_nestloop'), current_setting('transaction_read_only')"
        ).one()
        seen.append(("analyses" if "review_analyses" in statement else "other", *state))

    async with (
        _environment(settings) as env,
        restricted_user(admin_url, tmp_path / "mcp.env") as url,
    ):
        engine = create_read_only_engine(url)
        event.listen(engine.sync_engine, "before_cursor_execute", watch)
        try:
            async with connect(engine, env.mine) as client:
                metrics = await call(client, "get_review_metrics")
                issues = await call(client, "get_top_issues")
                await call(client, "search_reviews", query="pizza fria")
        finally:
            await engine.dispose()
    assert (metrics["reviews_counted"], issues["reviews_counted"]) == (6, 4)
    # Metrics, two of issues, and the coverage of the three tools. The search is left as it is.
    assert seen.count(("analyses", "off", "on")) == 6
    others = [item for item in seen if item[0] == "other"]
    assert others and set(others) == {("other", "on", "on")}
