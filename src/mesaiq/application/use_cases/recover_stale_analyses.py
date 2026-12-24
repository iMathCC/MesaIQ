"""RecoverStaleAnalysesUseCase fails analyses abandoned in PROCESSING."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from mesaiq.application.ports.unit_of_work import UnitOfWork

logger = logging.getLogger(__name__)

STALE_ANALYSIS_ERROR_SUMMARY = "Timeout de processamento excedido (tentativa abandonada)"


class RecoverStaleAnalysesUseCase:
    """Mark analyses stuck in PROCESSING beyond the timeout as FAILED.

    Recovered analyses with ``attempt_count < max_attempts`` become eligible again;
    the next reservation issues a new ``attempt_id`` that fences the abandoned attempt.
    """

    def __init__(self, uow_factory: Callable[[], UnitOfWork], timeout_seconds: int) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self._uow_factory = uow_factory
        self._timeout = timedelta(seconds=timeout_seconds)

    async def execute(self, *, now: datetime | None = None) -> int:
        """Fail stale analyses and return how many were recovered."""
        current = now or datetime.now(UTC)
        async with self._uow_factory() as uow:
            recovered = await uow.analyses.fail_stale_processing(
                stale_before=current - self._timeout,
                error_summary=STALE_ANALYSIS_ERROR_SUMMARY,
                finished_at=current,
            )
            await uow.commit()
        if recovered:
            logger.warning("Recovered %d stale analysis(es) as FAILED", recovered)
        return recovered
