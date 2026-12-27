"""Integration tests executing against a real isolated PostgreSQL database (mesaiq_test)."""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mesaiq.application.dtos.analysis import AnalysisConfig, AnalysisResult, AspectResult
from mesaiq.application.use_cases.process_pending_reviews import ProcessPendingReviewsUseCase
from mesaiq.config import Settings
from mesaiq.domain.entities.import_job import ImportJob as ImportJobEntity
from mesaiq.domain.entities.review import Review as ReviewEntity
from mesaiq.domain.enums import AnalysisStatus, AspectCategory, ImportJobStatus, Sentiment
from mesaiq.infrastructure.database.models import ImportJob as ImportJobModel
from mesaiq.infrastructure.database.models import Restaurant as RestaurantModel
from mesaiq.infrastructure.database.models import Review as ReviewModel
from mesaiq.infrastructure.database.repositories.restaurant_repository import (
    SqlAlchemyRestaurantRepository,
)
from mesaiq.infrastructure.database.repositories.review_repository import (
    SqlAlchemyReviewRepository,
)
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from mesaiq.main import create_app
from tests.database_guard import validate_test_database_url

pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def db_url() -> str:
    """Validate and return the test database URL enforcing strict mesaiq_test allowlist."""
    return validate_test_database_url(os.getenv("MESAIQ_TEST_DATABASE_URL"))


@pytest.fixture
async def async_tracked_restaurants(
    db_url: str,
) -> AsyncIterator[tuple[async_sessionmaker[AsyncSession], list[UUID]]]:
    """Yield a per-test session factory and list to track and clean up created restaurants."""
    engine = create_async_engine(db_url, echo=False)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    created_ids: list[UUID] = []

    try:
        yield factory, created_ids
    finally:
        if created_ids:
            async with factory() as session:
                # Respect FKs: delete children first, then restaurants
                await session.execute(
                    delete(ReviewModel).where(ReviewModel.restaurant_id.in_(created_ids))
                )
                await session.execute(
                    delete(ImportJobModel).where(ImportJobModel.restaurant_id.in_(created_ids))
                )
                await session.execute(
                    delete(RestaurantModel).where(RestaurantModel.id.in_(created_ids))
                )
                await session.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_real_postgres_restaurant_and_review_repositories(
    async_tracked_restaurants: tuple[async_sessionmaker[AsyncSession], list[UUID]],
) -> None:
    session_factory, tracked_ids = async_tracked_restaurants
    test_rest_id = uuid4()
    tracked_ids.append(test_rest_id)

    async with session_factory() as session:
        # 1. Create a real restaurant record in DB
        rest_model = RestaurantModel(id=test_rest_id, name="Restaurante Teste Real")
        session.add(rest_model)
        await session.commit()

    async with session_factory() as session:
        rest_repo = SqlAlchemyRestaurantRepository(session)
        found = await rest_repo.get_by_id(test_rest_id)
        assert found is not None
        assert found.id == test_rest_id
        assert found.name == "Restaurante Teste Real"

        # 2. Insert reviews with repository using ON CONFLICT DO NOTHING
        rev_repo = SqlAlchemyReviewRepository(session)
        rev1 = ReviewEntity(
            restaurant_id=test_rest_id,
            source_system="google",
            external_id="real-1",
            rating=5,
            content="Excelente comida real",
            reviewed_at=datetime.now(UTC),
        )
        rev2 = ReviewEntity(
            restaurant_id=test_rest_id,
            source_system="google",
            external_id="real-2",
            rating=4,
            content="Muito bom real",
            reviewed_at=datetime.now(UTC),
        )

        inserted, skipped = await rev_repo.insert_many_if_not_exists([rev1, rev2])
        await session.commit()
        assert inserted == 2
        assert skipped == 0

        # Try to re-insert rev1 (conflict expected -> skipped)
        rev1_dup = ReviewEntity(
            restaurant_id=test_rest_id,
            source_system="google",
            external_id="real-1",
            rating=1,  # different rating, must not overwrite
            content="Tentativa de overwrite",
            reviewed_at=datetime.now(UTC),
        )
        rev3 = ReviewEntity(
            restaurant_id=test_rest_id,
            source_system="google",
            external_id="real-3",
            rating=3,
            content="Terceira avaliacao",
            reviewed_at=datetime.now(UTC),
        )

        inserted_2, skipped_2 = await rev_repo.insert_many_if_not_exists([rev1_dup, rev3])
        await session.commit()
        assert inserted_2 == 1  # only rev3
        assert skipped_2 == 1  # rev1_dup was skipped

        # Verify rev1 was NOT overwritten in the database
        stmt = select(ReviewModel).where(
            ReviewModel.restaurant_id == test_rest_id,
            ReviewModel.external_id == "real-1",
        )
        result = await session.execute(stmt)
        saved_rev1 = result.scalar_one()
        assert saved_rev1.rating == 5
        assert saved_rev1.content == "Excelente comida real"


@pytest.mark.asyncio
async def test_real_postgres_multi_batch_rollback_on_failure(
    async_tracked_restaurants: tuple[async_sessionmaker[AsyncSession], list[UUID]],
) -> None:
    """Test that a failure injected during an intermediate batch causes a full rollback.

    Workflow:
    1. Create an isolated restaurant.
    2. Create an ImportJob in PROCESSING and commit its initial persistence.
    3. Configure repository batch size to 2 (with 6 reviews -> 3 batches).
    4. First batch inserts successfully in PostgreSQL.
    5. Second batch execution raises an error.
    6. Error propagates through UnitOfWork to trigger its transaction rollback.
    7. In a new session, verify 0 reviews were persisted from this import.
    8. The ImportJob is marked as FAILED in an error handler transaction.
    9. Verify ImportJob exists, is FAILED, and counters remain consistent (all 0).
    """
    session_factory, tracked_ids = async_tracked_restaurants
    rest_id = uuid4()
    tracked_ids.append(rest_id)

    # 1. Create isolated restaurant
    async with session_factory() as session:
        session.add(RestaurantModel(id=rest_id, name="Restaurante Batch Rollback"))
        await session.commit()

    # 2. Create ImportJob in PROCESSING and commit initial persistence
    job = ImportJobEntity(restaurant_id=rest_id)
    job.start_processing()
    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        await uow.import_jobs.create(job)
        await uow.commit()

    # 3. Prepare 6 reviews with batch_size=2 -> 3 batches
    reviews = [
        ReviewEntity(
            restaurant_id=rest_id,
            source_system="google",
            external_id=f"batch-rollback-{i}",
            rating=5,
            content=f"Conteudo {i}",
            reviewed_at=datetime.now(UTC),
        )
        for i in range(6)
    ]

    # 4 & 5 & 6. Injected failure on batch 2 escaping the context
    uow = SqlAlchemyUnitOfWork(session_factory)
    batch_count = 0

    with pytest.raises(RuntimeError, match="Injected database connection failure on batch 2!"):
        async with uow:
            uow.reviews._batch_size = 2
            uow_session = uow._session
            assert uow_session is not None
            real_execute = uow_session.execute

            async def injected_execute(statement, *args, **kwargs):  # type: ignore[no-untyped-def]
                nonlocal batch_count
                stmt_str = str(statement)
                if "INSERT INTO reviews" in stmt_str:
                    batch_count += 1
                    if batch_count == 2:
                        raise RuntimeError("Injected database connection failure on batch 2!")
                return await real_execute(statement, *args, **kwargs)

            uow_session.execute = injected_execute  # type: ignore[method-assign]

            # 7. Batch 1 succeeds; Batch 2 raises, escaping the context and
            # triggering automatic rollback in SqlAlchemyUnitOfWork.__aexit__
            await uow.reviews.insert_many_if_not_exists(reviews)
            await uow.commit()

    # 8. Mark job as FAILED in separate transaction (simulating use case error handler)
    async with SqlAlchemyUnitOfWork(session_factory) as fail_uow:
        job.fail(error_summary="Failed during batch 2")
        await fail_uow.import_jobs.update(job)
        await fail_uow.commit()

    # 9, 10, 11. Verify in fresh session: 0 reviews persisted and job is FAILED
    async with session_factory() as session:
        stmt = select(ReviewModel).where(ReviewModel.restaurant_id == rest_id)
        result = await session.execute(stmt)
        persisted_reviews = result.scalars().all()
        assert len(persisted_reviews) == 0  # FULL ROLLBACK confirmed: batch 1 was undone!

        # Check job status in DB
        job_stmt = select(ImportJobModel).where(ImportJobModel.id == job.id)
        job_result = await session.execute(job_stmt)
        db_job = job_result.scalar_one()
        assert db_job.status == "FAILED"
        assert db_job.rows_total == 0
        assert db_job.rows_imported == 0
        assert db_job.rows_skipped == 0
        assert db_job.rows_rejected == 0
        assert "Failed during batch 2" in (db_job.error_summary or "")


@pytest.mark.asyncio
async def test_real_postgres_import_job_lifecycle(
    async_tracked_restaurants: tuple[async_sessionmaker[AsyncSession], list[UUID]],
) -> None:
    session_factory, tracked_ids = async_tracked_restaurants
    rest_id = uuid4()
    tracked_ids.append(rest_id)

    async with session_factory() as session:
        session.add(RestaurantModel(id=rest_id, name="Restaurante Jobs"))
        await session.commit()

    uow = SqlAlchemyUnitOfWork(session_factory)
    async with uow:
        job = ImportJobEntity(restaurant_id=rest_id)
        job.start_processing()
        await uow.import_jobs.create(job)
        await uow.commit()

        # Check in DB
        fetched = await uow.import_jobs.get_by_id(job.id)
        assert fetched is not None
        assert fetched.status == ImportJobStatus.PROCESSING

        # Complete job
        job.complete(rows_total=3, rows_imported=2, rows_skipped=1, rows_rejected=0)
        await uow.import_jobs.update(job)
        await uow.commit()

        fetched_completed = await uow.import_jobs.get_by_id(job.id)
        assert fetched_completed is not None
        assert fetched_completed.status == ImportJobStatus.COMPLETED
        assert fetched_completed.rows_imported == 2


@pytest.mark.asyncio
async def test_real_postgres_api_upload_flow(
    async_tracked_restaurants: tuple[async_sessionmaker[AsyncSession], list[UUID]],
    db_url: str,
) -> None:
    session_factory, tracked_ids = async_tracked_restaurants
    rest_id = uuid4()
    tracked_ids.append(rest_id)

    async with session_factory() as session:
        session.add(RestaurantModel(id=rest_id, name="Restaurante Upload Real"))
        await session.commit()

    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url=SecretStr(db_url),
        environment="test",
        log_level="DEBUG",
    )

    app = create_app(settings)

    csv_data = (
        b"source_system,external_id,rating,content,reviewed_at\n"
        b"google,real-e2e-1,5,Tudo perfeito!,2026-10-15T12:00:00\n"
        b"google,real-e2e-1,4,Duplicada no arquivo,2026-10-15T13:00:00\n"
        b"ifood,real-e2e-2,1,Chegou revirado,2026-10-15T14:00:00\n"
        b"ifood,real-e2e-3,invalid,Rating ruim,2026-10-15T15:00:00\n"
    )

    with TestClient(app) as client:
        # First upload: 2 imported, 1 skipped (intra-file duplicate), 1 rejected (invalid rating)
        response = client.post(
            f"/api/v1/restaurants/{rest_id}/reviews/imports",
            files={"file": ("real_test.csv", csv_data, "text/csv")},
        )

        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "COMPLETED"
        assert body["rows_total"] == 4
        assert body["rows_imported"] == 2  # real-e2e-1 and real-e2e-2
        assert body["rows_skipped"] == 1  # duplicate real-e2e-1
        assert body["rows_rejected"] == 1  # invalid rating
        assert len(body["errors"]) == 1
        assert body["errors"][0]["field"] == "rating"

        # Second upload with the exact same file:
        # Previously imported reviews are now in the DB and must be SKIPPED, NOT overwritten
        response_reupload = client.post(
            f"/api/v1/restaurants/{rest_id}/reviews/imports",
            files={"file": ("real_test.csv", csv_data, "text/csv")},
        )

        assert response_reupload.status_code == 201
        body_reupload = response_reupload.json()
        assert body_reupload["status"] == "COMPLETED"
        assert body_reupload["rows_total"] == 4
        assert body_reupload["rows_imported"] == 0  # 0 new reviews
        assert body_reupload["rows_skipped"] == 3  # 1 intra-file + 2 existing in DB
        assert body_reupload["rows_rejected"] == 1  # invalid rating


async def test_fail_stale_processing_updates_only_old_processing_jobs(
    async_tracked_restaurants: tuple[async_sessionmaker[AsyncSession], list[UUID]],
) -> None:
    """The conditional UPDATE fails only PROCESSING jobs older than the cutoff."""
    session_factory, tracked_ids = async_tracked_restaurants
    rest_id = uuid4()
    tracked_ids.append(rest_id)
    now = datetime.now(UTC)

    async with session_factory() as session:
        session.add(RestaurantModel(id=rest_id, name="Stale Jobs"))
        await session.commit()

    old = ImportJobEntity(restaurant_id=rest_id, started_at=now - timedelta(hours=2))
    old.start_processing()
    recent = ImportJobEntity(restaurant_id=rest_id, started_at=now)
    recent.start_processing()

    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        await uow.import_jobs.create(old)
        await uow.import_jobs.create(recent)
        await uow.commit()

    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        recovered = await uow.import_jobs.fail_stale_processing(
            stale_before=now - timedelta(minutes=15),
            error_summary="abandoned",
            finished_at=now,
        )
        await uow.commit()

    assert recovered == 1
    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        reloaded_old = await uow.import_jobs.get_by_id(old.id)
        reloaded_recent = await uow.import_jobs.get_by_id(recent.id)
    assert reloaded_old is not None
    assert reloaded_old.status == ImportJobStatus.FAILED
    assert reloaded_old.error_summary == "abandoned"
    assert reloaded_recent is not None
    assert reloaded_recent.status == ImportJobStatus.PROCESSING


# --- Review analyses (Entrega 3) -------------------------------------------------

ANALYSIS_CONFIG = AnalysisConfig(provider_name="gemini", model_name="m1", prompt_version="v1")
ANALYSIS_RESULT = AnalysisResult(
    overall_sentiment=Sentiment.NEGATIVE,
    summary="Entrega lenta.",
    aspects=[
        AspectResult(
            category=AspectCategory.DELIVERY, sentiment=Sentiment.NEGATIVE, evidence="demorou"
        ),
        AspectResult(
            category=AspectCategory.FOOD_QUALITY, sentiment=Sentiment.POSITIVE, evidence="saborosa"
        ),
    ],
)


async def _seed_reviews(
    session_factory: async_sessionmaker[AsyncSession],
    tracked_ids: list[UUID],
    count: int,
) -> tuple[UUID, list[ReviewEntity]]:
    rest_id = uuid4()
    tracked_ids.append(rest_id)
    reviews = [
        ReviewEntity(
            restaurant_id=rest_id,
            source_system="google",
            external_id=f"an-{i}",
            rating=4,
            content=f"Comida saborosa mas demorou {i}",
            reviewed_at=datetime(2026, 1, i + 1, tzinfo=UTC),
        )
        for i in range(count)
    ]
    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        async with session_factory() as session:
            session.add(RestaurantModel(id=rest_id, name="Analises"))
            await session.commit()
        await uow.reviews.insert_many_if_not_exists(reviews)
        await uow.commit()
    return rest_id, reviews


async def test_reserve_complete_persists_aspects_and_is_current(
    async_tracked_restaurants: tuple[async_sessionmaker[AsyncSession], list[UUID]],
) -> None:
    session_factory, tracked_ids = async_tracked_restaurants
    rest_id, reviews = await _seed_reviews(session_factory, tracked_ids, 2)

    attempt_id = uuid4()
    now = datetime.now(UTC)
    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        reserved = await uow.analyses.reserve_next(
            restaurant_id=rest_id,
            config=ANALYSIS_CONFIG,
            max_attempts=3,
            attempt_id=attempt_id,
            now=now,
        )
        await uow.commit()
    assert reserved is not None
    assert reserved.review_id == reviews[0].id  # oldest reviewed_at first
    assert reserved.attempt_count == 1

    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        assert await uow.analyses.complete(
            analysis_id=reserved.analysis_id,
            attempt_id=attempt_id,
            result=ANALYSIS_RESULT,
            finished_at=now,
        )
        await uow.commit()

    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        current = await uow.analyses.get_current(review_id=reviews[0].id, config=ANALYSIS_CONFIG)
        other_config = AnalysisConfig("gemini", "m2", "v1")
        assert await uow.analyses.get_current(review_id=reviews[0].id, config=other_config) is None
    assert current is not None
    assert current.status == AnalysisStatus.COMPLETED
    assert current.overall_sentiment == Sentiment.NEGATIVE
    assert {a.category for a in current.aspects} == {
        AspectCategory.DELIVERY,
        AspectCategory.FOOD_QUALITY,
    }

    # The completed review is no longer eligible; the second one is.
    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        nxt = await uow.analyses.reserve_next(
            restaurant_id=rest_id,
            config=ANALYSIS_CONFIG,
            max_attempts=3,
            attempt_id=uuid4(),
            now=now,
        )
        await uow.commit()
    assert nxt is not None
    assert nxt.review_id == reviews[1].id


async def test_stale_attempt_is_fenced_and_persists_nothing(
    async_tracked_restaurants: tuple[async_sessionmaker[AsyncSession], list[UUID]],
) -> None:
    session_factory, tracked_ids = async_tracked_restaurants
    rest_id, reviews = await _seed_reviews(session_factory, tracked_ids, 1)
    now = datetime.now(UTC)

    old_attempt = uuid4()
    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        first = await uow.analyses.reserve_next(
            restaurant_id=rest_id,
            config=ANALYSIS_CONFIG,
            max_attempts=3,
            attempt_id=old_attempt,
            now=now - timedelta(hours=1),
        )
        await uow.commit()
    assert first is not None

    # Timeout recovery fails it; a new attempt re-reserves with a new attempt_id.
    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        assert (
            await uow.analyses.fail_stale_processing(
                stale_before=now - timedelta(minutes=5),
                error_summary="abandoned",
                finished_at=now,
            )
            >= 1
        )
        new_attempt = uuid4()
        second = await uow.analyses.reserve_next(
            restaurant_id=rest_id,
            config=ANALYSIS_CONFIG,
            max_attempts=3,
            attempt_id=new_attempt,
            now=now,
        )
        await uow.commit()
    assert second is not None
    assert second.analysis_id == first.analysis_id
    assert second.attempt_count == 2

    # The late result of the old attempt is rejected for both complete and fail.
    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        assert not await uow.analyses.complete(
            analysis_id=first.analysis_id,
            attempt_id=old_attempt,
            result=ANALYSIS_RESULT,
            finished_at=now,
        )
        assert not await uow.analyses.fail(
            analysis_id=first.analysis_id,
            attempt_id=old_attempt,
            error_summary="late",
            finished_at=now,
        )
        await uow.commit()

    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        current = await uow.analyses.get_current(review_id=reviews[0].id, config=ANALYSIS_CONFIG)
    assert current is not None
    assert current.status == AnalysisStatus.PROCESSING
    assert current.attempt_id == new_attempt
    assert current.aspects == []
    assert current.summary is None


async def test_failed_analysis_respects_max_attempts_and_exclusions(
    async_tracked_restaurants: tuple[async_sessionmaker[AsyncSession], list[UUID]],
) -> None:
    session_factory, tracked_ids = async_tracked_restaurants
    rest_id, reviews = await _seed_reviews(session_factory, tracked_ids, 1)
    now = datetime.now(UTC)

    for expected_attempt in (1, 2):
        attempt = uuid4()
        async with SqlAlchemyUnitOfWork(session_factory) as uow:
            reserved = await uow.analyses.reserve_next(
                restaurant_id=rest_id,
                config=ANALYSIS_CONFIG,
                max_attempts=2,
                attempt_id=attempt,
                now=now,
            )
            assert reserved is not None
            assert reserved.attempt_count == expected_attempt
            assert await uow.analyses.fail(
                analysis_id=reserved.analysis_id,
                attempt_id=attempt,
                error_summary="boom",
                finished_at=now,
            )
            await uow.commit()

    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        exhausted = await uow.analyses.reserve_next(
            restaurant_id=rest_id,
            config=ANALYSIS_CONFIG,
            max_attempts=2,
            attempt_id=uuid4(),
            now=now,
        )
        # A higher limit makes it eligible again, unless excluded for this run.
        excluded = await uow.analyses.reserve_next(
            restaurant_id=rest_id,
            config=ANALYSIS_CONFIG,
            max_attempts=5,
            attempt_id=uuid4(),
            now=now,
            exclude_review_ids=frozenset({reviews[0].id}),
        )
    assert exhausted is None
    assert excluded is None


async def test_concurrent_reservations_never_share_a_review(
    async_tracked_restaurants: tuple[async_sessionmaker[AsyncSession], list[UUID]],
) -> None:
    """Two open transactions reserve different reviews thanks to SKIP LOCKED."""
    session_factory, tracked_ids = async_tracked_restaurants
    rest_id, _ = await _seed_reviews(session_factory, tracked_ids, 2)
    now = datetime.now(UTC)

    async with SqlAlchemyUnitOfWork(session_factory) as uow_a:
        a = await uow_a.analyses.reserve_next(
            restaurant_id=rest_id,
            config=ANALYSIS_CONFIG,
            max_attempts=3,
            attempt_id=uuid4(),
            now=now,
        )
        async with SqlAlchemyUnitOfWork(session_factory) as uow_b:
            b = await uow_b.analyses.reserve_next(
                restaurant_id=rest_id,
                config=ANALYSIS_CONFIG,
                max_attempts=3,
                attempt_id=uuid4(),
                now=now,
            )
            third = await uow_b.analyses.reserve_next(
                restaurant_id=rest_id,
                config=ANALYSIS_CONFIG,
                max_attempts=3,
                attempt_id=uuid4(),
                now=now,
            )
            await uow_b.commit()
        await uow_a.commit()

    assert a is not None
    assert b is not None
    assert a.review_id != b.review_id
    assert third is None


async def test_analysis_with_invented_evidence_is_stored_as_failed_without_aspects(
    async_tracked_restaurants: tuple[async_sessionmaker[AsyncSession], list[UUID]],
) -> None:
    session_factory, tracked_ids = async_tracked_restaurants
    rest_id, reviews = await _seed_reviews(session_factory, tracked_ids, 2)
    invented = ANALYSIS_RESULT.model_copy(deep=True)
    invented.aspects[1].evidence = "sobremesa inventada"
    answers = [invented, ANALYSIS_RESULT]

    class ScriptedLLM:
        async def analyze_review(self, content: str) -> AnalysisResult:
            return answers.pop(0)

    use_case = ProcessPendingReviewsUseCase(
        uow_factory=lambda: SqlAlchemyUnitOfWork(session_factory),
        llm=ScriptedLLM(),
        config=ANALYSIS_CONFIG,
        max_attempts=3,
        processing_timeout_seconds=300,
    )
    result = await use_case.execute(restaurant_id=rest_id, limit=2)
    assert (result.completed, result.failed) == (1, 1)

    async with SqlAlchemyUnitOfWork(session_factory) as uow:
        failed = await uow.analyses.get_current(review_id=reviews[0].id, config=ANALYSIS_CONFIG)
        valid = await uow.analyses.get_current(review_id=reviews[1].id, config=ANALYSIS_CONFIG)
    assert failed is not None and valid is not None
    assert failed.status == AnalysisStatus.FAILED
    assert failed.error_summary == "1 of 2 evidence excerpts not found in the review"
    assert (failed.overall_sentiment, failed.summary, failed.aspects) == (None, None, [])
    assert valid.status == AnalysisStatus.COMPLETED
    assert len(valid.aspects) == 2
