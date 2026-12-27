"""Data the database cannot store must fail alone (real PostgreSQL, mesaiq_test)."""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mesaiq.application.dtos.analysis import AnalysisConfig, AnalysisResult, AspectResult
from mesaiq.application.ports.llm_provider import LLMProviderError
from mesaiq.application.ports.repositories import AnalysisRejectedError
from mesaiq.application.use_cases.process_pending_reviews import ProcessPendingReviewsUseCase
from mesaiq.config import Settings
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.entities.review import Review
from mesaiq.domain.entities.review_analysis import ReviewAnalysis
from mesaiq.domain.enums import AnalysisStatus, AspectCategory, Sentiment
from mesaiq.infrastructure.database.models import Restaurant as RestaurantModel
from mesaiq.infrastructure.database.repositories.analysis_repository import (
    SqlAlchemyAnalysisRepository,
)
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from mesaiq.main import create_app
from tests.database_guard import validate_test_database_url

pytestmark = pytest.mark.integration

CONFIG = AnalysisConfig("gemini", "m1", "v1")
GOOD = AnalysisResult(
    overall_sentiment=Sentiment.POSITIVE,
    summary="Gostou.",
    aspects=[
        AspectResult(
            category=AspectCategory.FOOD_QUALITY, sentiment=Sentiment.POSITIVE, evidence="comida"
        )
    ],
)


class Env:
    """A restaurant with three reviews in the test database."""

    def __init__(self, url: str, factory: async_sessionmaker[AsyncSession]) -> None:
        self.url = url
        self.factory = factory
        self.restaurant = Restaurant(name="Dados inválidos")
        self.reviews = [
            Review(
                restaurant_id=self.restaurant.id,
                source_system="google",
                external_id=f"r{day}",
                rating=4,
                content="Boa comida",
                reviewed_at=datetime(2026, 1, day, tzinfo=UTC),
            )
            for day in (1, 2, 3)
        ]

    async def analyses(self) -> list[ReviewAnalysis | None]:
        async with SqlAlchemyUnitOfWork(self.factory) as uow:
            return [
                await uow.analyses.get_current(review_id=review.id, config=CONFIG)
                for review in self.reviews
            ]

    def use_case(
        self, answers: list[AnalysisResult | Exception], uow_class: type[SqlAlchemyUnitOfWork]
    ) -> ProcessPendingReviewsUseCase:
        class ScriptedLLM:
            async def analyze_review(self, content: str) -> AnalysisResult:
                answer = answers.pop(0)
                if isinstance(answer, Exception):
                    raise answer
                return answer

        return ProcessPendingReviewsUseCase(
            uow_factory=lambda: uow_class(self.factory),
            llm=ScriptedLLM(),
            config=CONFIG,
            max_attempts=3,
            processing_timeout_seconds=300,
        )


@pytest.fixture
async def env() -> AsyncIterator[Env]:
    url = validate_test_database_url(os.getenv("MESAIQ_TEST_DATABASE_URL"))
    engine = create_async_engine(url)
    environment = Env(url, async_sessionmaker(bind=engine, expire_on_commit=False))
    async with SqlAlchemyUnitOfWork(environment.factory) as uow:
        await uow.restaurants.create(environment.restaurant)
        await uow.reviews.insert_many_if_not_exists(environment.reviews)
        await uow.commit()
    try:
        yield environment
    finally:
        async with environment.factory() as session:
            await session.execute(
                delete(RestaurantModel).where(RestaurantModel.id == environment.restaurant.id)
            )
            await session.commit()
        await engine.dispose()


class UnknownSentiment(StrEnum):
    """A value that only the CHECK constraint of the database rejects."""

    MIXED = "mixed"


def _summary(value: str) -> AnalysisResult:
    return GOOD.model_copy(update={"summary": value})


def _evidence(value: str) -> AnalysisResult:
    return GOOD.model_copy(
        update={"aspects": [GOOD.aspects[0].model_copy(update={"evidence": value})]}
    )


@pytest.mark.parametrize(
    ("bad", "error"),
    [
        (_summary("segredo\x00"), "summary contains an invalid character"),
        (_summary("segredo\ud800"), "summary contains an invalid character"),
        (_evidence("comida\x00"), "evidence contains an invalid character"),
        (_evidence("comida\ud800"), "evidence contains an invalid character"),
        (
            GOOD.model_copy(update={"overall_sentiment": UnknownSentiment.MIXED}),
            "The database rejected the analysis (SQLSTATE 23514)",
        ),
        (LLMProviderError("model 'x\x00'"), "Unexpected error: LLMProviderError"),
    ],
    ids=[
        "summary-null",
        "summary-surrogate",
        "evidence-null",
        "evidence-surrogate",
        "constraint",
        "error-message",
    ],
)
async def test_unstorable_analysis_fails_alone_and_the_batch_continues(
    env: Env, bad: AnalysisResult | Exception, error: str
) -> None:
    use_case = env.use_case([GOOD, bad, GOOD], SqlAlchemyUnitOfWork)
    result = await use_case.execute(restaurant_id=env.restaurant.id, limit=3)

    assert (result.completed, result.failed) == (2, 1)
    first, failed, last = await env.analyses()
    assert first is not None and failed is not None and last is not None
    assert (first.status, last.status) == (AnalysisStatus.COMPLETED, AnalysisStatus.COMPLETED)
    assert failed.status == AnalysisStatus.FAILED
    assert failed.error_summary == error
    assert (failed.overall_sentiment, failed.summary, failed.aspects) == (None, None, [])


async def test_repository_reports_data_exceptions_as_rejected(env: Env) -> None:
    """SQLSTATE class 22, which the use case normally prevents by checking the text."""
    attempt_id = uuid4()
    now = datetime.now(UTC)
    async with SqlAlchemyUnitOfWork(env.factory) as uow:
        reserved = await uow.analyses.reserve_next(
            restaurant_id=env.restaurant.id,
            config=CONFIG,
            max_attempts=3,
            attempt_id=attempt_id,
            now=now,
        )
        await uow.commit()
    assert reserved is not None

    with pytest.raises(AnalysisRejectedError) as info:
        async with SqlAlchemyUnitOfWork(env.factory) as uow:
            await uow.analyses.complete(
                analysis_id=reserved.analysis_id,
                attempt_id=attempt_id,
                result=_summary("segredo\x00"),
                finished_at=now,
            )
    assert str(info.value) == "The database rejected the analysis (SQLSTATE 22021)"


async def test_lost_connection_while_saving_is_not_hidden(env: Env) -> None:
    class DroppedConnectionRepository(SqlAlchemyAnalysisRepository):
        async def complete(self, **kwargs: Any) -> bool:
            pid = (await self._session.execute(select(func.pg_backend_pid()))).scalar_one()
            async with env.factory() as other:
                await other.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})
            return await super().complete(**kwargs)

    class DroppedConnectionUnitOfWork(SqlAlchemyUnitOfWork):
        async def __aenter__(self) -> SqlAlchemyUnitOfWork:
            uow = await super().__aenter__()
            assert self._session is not None
            self.analyses = DroppedConnectionRepository(self._session)
            return uow

    answers: list[AnalysisResult | Exception] = [GOOD, GOOD, GOOD]
    use_case = env.use_case(answers, DroppedConnectionUnitOfWork)
    with pytest.raises(DBAPIError):
        await use_case.execute(restaurant_id=env.restaurant.id, limit=3)
    assert len(answers) == 2  # the batch stopped at the first review


@pytest.mark.parametrize(
    ("header", "column"),
    [
        ("a\x00,a\x00,source_system,external_id,rating,content,reviewed_at", 1),
        ("source_system\x00,external_id,rating,content,reviewed_at", 1),
        ("source_system,external_id,rating,content,reviewed_at,a\x00", 6),
    ],
)
async def test_null_character_in_csv_header_ends_as_failed(
    env: Env, header: str, column: int
) -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None, environment="test", database_url=SecretStr(env.url)
    )
    row = ",".join("x" for _ in header.split(","))
    base = f"/api/v1/restaurants/{env.restaurant.id}/reviews/imports"
    with TestClient(create_app(settings), raise_server_exceptions=False) as client:
        response = client.post(
            base, files={"file": ("r.csv", f"{header}\n{row}\n".encode(), "text/csv")}
        )
        assert response.status_code == 201
        body = response.json()
        job = client.get(f"{base}/{UUID(body['import_job_id'])}").json()

    assert (body["status"], job["status"]) == ("FAILED", "FAILED")
    expected = (
        f"Structural error in CSV file: CSV header contains an invalid character in column {column}"
    )
    assert body["error_summary"] == job["error_summary"] == expected
    assert job["finished_at"] is not None
