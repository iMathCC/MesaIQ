"""Both searches of the quality evaluation, on mesaiq_test and with invented reviews."""

import os
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from evals.real.prepare import HEADER
from evals.real.quality_files import Question
from evals.real.quality_search import search_all
from evals.real.source import SourceError
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mesaiq.infrastructure.database.models import Restaurant
from tests.database_guard import validate_test_database_url
from tests.embedding_fakes import FakeEmbeddingProvider

pytestmark = pytest.mark.integration

QUESTIONS = [
    Question(restaurant=1, number=1, text="A sopa é boa?"),
    Question(restaurant=2, number=1, text="A sopa é boa?"),
    Question(restaurant=1, number=2, text="Tem estacionamento?"),
]


def csv_of(restaurant: int, texts: list[str]) -> bytes:
    rows = [f"inventada,r{restaurant}-{n},4,{text},2026-01-01,," for n, text in enumerate(texts, 1)]
    return "\n".join([",".join(HEADER), *rows]).encode()


FILES = [
    csv_of(1, ["A sopa estava boa", "Que sopa", *(f"Comentário {n}" for n in range(5))]),
    csv_of(2, ["A sopa daqui é fria", *(f"Nota {n}" for n in range(6))]),
]


@pytest.fixture
async def sessions() -> AsyncIterator[tuple[async_sessionmaker[AsyncSession], list[UUID]]]:
    url = validate_test_database_url(os.environ.get("MESAIQ_TEST_DATABASE_URL"))
    engine = create_async_engine(url)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    created: list[UUID] = []
    try:
        yield factory, created
    finally:
        async with factory() as session:
            await session.execute(delete(Restaurant).where(Restaurant.id.in_(created)))
            await session.commit()
        await engine.dispose()


async def test_both_searches_stay_in_the_restaurant_of_the_question(
    sessions: tuple[async_sessionmaker[AsyncSession], list[UUID]],
) -> None:
    factory, created = sessions
    said: list[str] = []
    found = await search_all(
        factory, FakeEmbeddingProvider(), FILES, QUESTIONS, said.append, created
    )
    assert [len(found[question, "semantic"]) for question in range(3)] == [5, 5, 5]
    for (question, _), codes in found.items():
        assert all(code.startswith(f"r{QUESTIONS[question].restaurant}-") for code in codes)
    assert set(found[0, "text"]) == {"r1-1", "r1-2"}
    assert found[1, "text"] == ["r2-1"]
    assert found[2, "text"] == []  # no review has the word
    assert said == [
        "14 avaliações importadas ao todo",
        "14 vetores gerados",
        "3 perguntas feitas nas 2 buscas",
    ]


async def test_a_refused_review_stops_the_searches(
    sessions: tuple[async_sessionmaker[AsyncSession], list[UUID]],
) -> None:
    factory, created = sessions
    broken = FILES[0].replace(b",4,Que sopa", b",9,Que sopa")
    with pytest.raises(SourceError, match="não gravou todas") as error:
        await search_all(
            factory, FakeEmbeddingProvider(), [broken, FILES[1]], QUESTIONS, print, created
        )
    assert "sopa" not in str(error.value)
