"""Tables that PostgreSQL knows nothing about, as right after a big load, and the plans on them."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from sqlalchemy import Executable, Select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.expression import ClauseElement

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.infrastructure.database.base import Base

SCHEMA = "mesaiq_sem_estatisticas"
SEARCH_PATH = {"server_settings": {"search_path": f"{SCHEMA}, public"}}
CONFIG = AnalysisConfig("gemini", "active-model", "v1")
MINE, OTHER = UUID(int=1), UUID(int=2)
TABLES = ("restaurants", "reviews", "review_analyses", "review_aspects", "review_embeddings")

# 3,000 reviews in 5 months, one in four of another restaurant. Of each ten, one has no analysis,
# one has a failed one and one only has it from another model.
LOAD = [
    f"INSERT INTO restaurants (id, name) VALUES ('{MINE}', 'Um'), ('{OTHER}', 'Outro')",  # noqa: S608
    f"""
    INSERT INTO reviews
        (id, restaurant_id, source_system, external_id, rating, content, reviewed_at, imported_at)
    SELECT md5('r' || n)::uuid, CASE WHEN n % 4 = 0 THEN '{OTHER}' ELSE '{MINE}' END::uuid,
        'google', n, 1 + n * 7 % 5, 'Texto ' || n, '2026-01-01T12:00Z'::timestamptz
        + n * 37 % 150 * interval '1 day', now()
    FROM generate_series(1, 3000) n
    """,  # noqa: S608
    """
    INSERT INTO review_analyses
        (id, review_id, provider_name, model_name, prompt_version, status, overall_sentiment)
    SELECT md5('a' || n)::uuid, md5('r' || n)::uuid, 'gemini',
        CASE WHEN n % 10 = 1 THEN 'other-model' ELSE 'active-model' END, 'v1',
        CASE WHEN n % 10 = 2 THEN 'FAILED' ELSE 'COMPLETED' END,
        (ARRAY['positive', 'neutral', 'negative'])[1 + n / 10 % 3]
    FROM generate_series(1, 3000) n WHERE n % 10 <> 0
    """,
    """
    INSERT INTO review_aspects (id, analysis_id, category, sentiment, evidence)
    SELECT md5('s' || n || '-' || k)::uuid, md5('a' || n)::uuid,
        (ARRAY['food_quality', 'delivery', 'packaging', 'customer_service', 'other'])[
            1 + (n / 7 + k) % 5],
        CASE WHEN n % 5 = 4 THEN 'positive' ELSE 'negative' END, 'trecho ' || n || '-' || k
    FROM generate_series(1, 3000) n, generate_series(1, 2) k WHERE n % 10 <> 0 AND n % 3 <> 0
    """,
]


class _Explain(Executable, ClauseElement):
    inherit_cache = False

    def __init__(self, statement: ClauseElement) -> None:
        self.statement = statement


@compiles(_Explain)
def _explain(element: _Explain, compiler: Any, **options: Any) -> str:
    return "EXPLAIN (FORMAT JSON) " + str(compiler.process(element.statement, **options))


class WatchedSession(AsyncSession):
    """Keep the plan of every query that reads analyses, as it is when the query runs."""

    plans: list[dict[str, Any]]
    adjusted = True

    async def execute(self, statement: Any, *args: Any, **options: Any) -> Any:
        if not self.adjusted and "enable_nestloop" in str(statement):
            return None  # as it was before the adjustment
        if isinstance(statement, Select) and "review_analyses" in str(statement):
            found = (await super().execute(_Explain(statement))).scalar_one()
            self.plans.append((json.loads(found) if isinstance(found, str) else found)[0]["Plan"])
        return await super().execute(statement, *args, **options)


def tables_of(plan: dict[str, Any]) -> set[str]:
    found = {plan["Relation Name"]} if "Relation Name" in plan else set()
    return found.union(*(tables_of(child) for child in plan.get("Plans", [])))


def compares_each_with_each(plan: dict[str, Any]) -> bool:
    """A Nested Loop with reviews on one side and analyses on the other."""
    children = plan.get("Plans", [])
    if plan["Node Type"] == "Nested Loop":
        outer, inner = (tables_of(child) for child in children[:2])
        for one, two in ((outer, inner), (inner, outer)):
            if "reviews" in one and "review_analyses" in two:
                return True
    return any(compares_each_with_each(child) for child in children)


@asynccontextmanager
async def loaded_schema(url: str) -> AsyncIterator[AsyncEngine]:
    """Copies that several connections can see, unlike temporary tables.

    Autovacuum is off only in them. The engine gives the usual names to the copies.
    """
    admin = create_async_engine(url)
    engine = create_async_engine(url, connect_args=SEARCH_PATH)
    drop = f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"
    try:
        async with admin.begin() as connection:
            await connection.exec_driver_sql(drop)
            await connection.exec_driver_sql(f"CREATE SCHEMA {SCHEMA}")
        async with engine.begin() as connection:
            # Without checkfirst=False, the tables of public would be found and used instead.
            await connection.run_sync(Base.metadata.create_all, checkfirst=False)
            for table in Base.metadata.tables:
                await connection.exec_driver_sql(
                    f"ALTER TABLE {SCHEMA}.{table} SET "
                    "(autovacuum_enabled = false, toast.autovacuum_enabled = false)"
                )
            for statement in LOAD:
                await connection.exec_driver_sql(statement)
        yield engine
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.exec_driver_sql(drop)
        await admin.dispose()
