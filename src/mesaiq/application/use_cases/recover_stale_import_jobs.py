"""RecoverStaleImportJobsUseCase fails ImportJobs abandoned in PROCESSING."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from mesaiq.application.ports.unit_of_work import UnitOfWork

logger = logging.getLogger(__name__)

STALE_IMPORT_ERROR_SUMMARY = (
    "Import abandoned: job stayed in PROCESSING beyond the configured timeout "
    "(process likely interrupted)."
)


class RecoverStaleImportJobsUseCase:
    """Mark jobs stuck in PROCESSING for longer than the timeout as FAILED.

    A job is left in PROCESSING when the process dies between creating the job
    and finalizing it. Already persisted reviews are untouched, and the file can
    be imported again: deduplication skips rows that were already stored.
    """

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        timeout_seconds: int,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self._uow_factory = uow_factory
        self._timeout = timedelta(seconds=timeout_seconds)

    async def execute(self, *, now: datetime | None = None) -> int:
        """Fail stale jobs and return how many were recovered."""
        current = now or datetime.now(UTC)
        async with self._uow_factory() as uow:
            recovered = await uow.import_jobs.fail_stale_processing(
                stale_before=current - self._timeout,
                error_summary=STALE_IMPORT_ERROR_SUMMARY,
                finished_at=current,
            )
            await uow.commit()
        if recovered:
            logger.warning("Recovered %d stale import job(s) as FAILED", recovered)
        return recovered
