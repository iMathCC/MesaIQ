"""Preparation of the demonstration, on mesaiq_test and with a fake search model."""

import os

import pytest
from evals.demo import RESTAURANT_IDS, DemoRefusedError, demo_config, demo_url, fill
from sqlalchemy import delete
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.infrastructure.database.models import Restaurant, ReviewEmbedding
from tests.database_guard import validate_test_database_url
from tests.embedding_fakes import FakeEmbeddingProvider

ADMIN = "postgresql+asyncpg://user:segredo@localhost:5433/mesaiq"


@pytest.mark.parametrize("name", ["mesaiq", "mesaiq_test", "postgres", "MESAIQ_DEMO", ""])
def test_refuses_any_other_database(name: str) -> None:
    with pytest.raises(DemoRefusedError, match="mesaiq_demo") as error:
        demo_url(ADMIN, name)
    assert "segredo" not in str(error.value)


def test_keeps_the_server_and_changes_only_the_database() -> None:
    assert demo_url(ADMIN, "mesaiq_demo") == make_url(ADMIN).set(database="mesaiq_demo")
    assert demo_config() == AnalysisConfig("gemini", "gemini-3.5-flash-lite", "v1")


@pytest.mark.integration
async def test_can_run_again_without_duplicating() -> None:
    engine = create_async_engine(
        validate_test_database_url(os.environ.get("MESAIQ_TEST_DATABASE_URL"))
    )
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    embeddings = FakeEmbeddingProvider()
    try:
        assert await fill(sessions, embeddings) == (True, (215, 205, 215))
        assert await fill(sessions, embeddings) == (False, (215, 205, 215))
        # An interrupted preparation, without some vectors, is completed.
        async with sessions() as session:
            await session.execute(delete(ReviewEmbedding))
            await session.commit()
        assert await fill(sessions, embeddings) == (True, (215, 205, 215))
    finally:
        async with sessions() as session:
            mine = Restaurant.id.in_(RESTAURANT_IDS.values())
            await session.execute(delete(Restaurant).where(mine))
            await session.commit()
        await engine.dispose()
