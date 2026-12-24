"""Unit tests for RecoverStaleImportJobsUseCase."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from mesaiq.application.use_cases.recover_stale_import_jobs import (
    STALE_IMPORT_ERROR_SUMMARY,
    RecoverStaleImportJobsUseCase,
)
from mesaiq.domain.entities.import_job import ImportJob
from mesaiq.domain.enums import ImportJobStatus
from tests.unit.test_use_case_import_reviews import (
    FakeImportJobRepository,
    FakeRestaurantRepository,
    FakeReviewRepository,
    FakeUnitOfWork,
)

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)


def _processing_job(age: timedelta) -> ImportJob:
    job = ImportJob(restaurant_id=uuid4(), started_at=NOW - age)
    job.start_processing()
    return job


async def test_fails_only_stale_processing_jobs() -> None:
    jobs_repo = FakeImportJobRepository()
    stale = _processing_job(timedelta(hours=2))
    fresh = _processing_job(timedelta(minutes=1))
    done = _processing_job(timedelta(hours=3))
    done.complete(rows_total=0, rows_imported=0, rows_skipped=0, rows_rejected=0)
    for job in (stale, fresh, done):
        await jobs_repo.create(job)

    use_case = RecoverStaleImportJobsUseCase(
        uow_factory=lambda: FakeUnitOfWork(
            FakeRestaurantRepository({}), FakeReviewRepository(), jobs_repo
        ),
        timeout_seconds=900,
    )

    assert await use_case.execute(now=NOW) == 1
    assert stale.status == ImportJobStatus.FAILED
    assert stale.error_summary == STALE_IMPORT_ERROR_SUMMARY
    assert stale.finished_at == NOW
    assert fresh.status == ImportJobStatus.PROCESSING
    assert done.status == ImportJobStatus.COMPLETED


async def test_returns_zero_when_nothing_is_stale() -> None:
    use_case = RecoverStaleImportJobsUseCase(
        uow_factory=lambda: FakeUnitOfWork(
            FakeRestaurantRepository({}), FakeReviewRepository(), FakeImportJobRepository()
        ),
        timeout_seconds=900,
    )
    assert await use_case.execute(now=NOW) == 0


def test_rejects_non_positive_timeout() -> None:
    with pytest.raises(ValueError, match="positive"):
        RecoverStaleImportJobsUseCase(uow_factory=lambda: None, timeout_seconds=0)  # type: ignore[arg-type,return-value]
