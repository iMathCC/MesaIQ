"""The expected numbers of the evaluation, against the metrics computed in SQL."""

import os
from uuid import UUID

import pytest
from evals.answers.dataset import store_dataset
from evals.answers.records import QUESTIONS_PATH, SMOKE_QUESTIONS_PATH, AnswerQuestion
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.answers import ReviewMetricsArguments, TopIssuesArguments
from mesaiq.application.services.answer_tools import AnswerTools
from mesaiq.infrastructure.database.models import Restaurant
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from tests.database_guard import validate_test_database_url
from tests.embedding_fakes import FakeEmbeddingProvider

pytestmark = pytest.mark.integration

CONFIG = AnalysisConfig("fake", "m1", "v1")


async def test_expected_numbers_match_the_database() -> None:
    engine = create_async_engine(
        validate_test_database_url(os.environ.get("MESAIQ_TEST_DATABASE_URL"))
    )
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    embeddings = FakeEmbeddingProvider()
    restaurants: dict[str, UUID] = {}
    checked = 0
    try:
        await store_dataset(
            lambda: SqlAlchemyUnitOfWork(factory), factory, embeddings, CONFIG, restaurants
        )
        questions = AnswerQuestion.load(QUESTIONS_PATH) + AnswerQuestion.load(SMOKE_QUESTIONS_PATH)
        for question in questions:
            tools = AnswerTools(
                lambda: SqlAlchemyUnitOfWork(factory),
                embeddings,
                CONFIG,
                restaurants[question.restaurant],
            )
            for expected in (metric for group in question.expected for metric in group):
                period = {"start_date": expected.start_date, "end_date": expected.end_date}
                evidence = await tools.run(
                    [
                        ("get_review_metrics", ReviewMetricsArguments.model_validate(period)),
                        ("get_top_issues", TopIssuesArguments.model_validate(period)),
                    ]
                )
                found = {key.partition(".")[2]: m.value for key, m in evidence.metrics.items()}
                assert found[expected.metric] == expected.value, question.question
                checked += 1
        assert checked == 13
    finally:
        async with factory() as session:
            await session.execute(delete(Restaurant).where(Restaurant.id.in_(restaurants.values())))
            await session.commit()
        await engine.dispose()
