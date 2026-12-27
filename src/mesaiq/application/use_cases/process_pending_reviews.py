"""ProcessPendingReviewsUseCase analyzes reviews with the LLM, one reservation at a time."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from mesaiq.application.dtos.analysis import (
    AnalysisConfig,
    ProcessPendingResult,
    ReservedAnalysis,
    StopReason,
)
from mesaiq.application.ports.llm_provider import (
    LLMProvider,
    LLMProviderError,
    LLMRefusedError,
)
from mesaiq.application.ports.repositories import AnalysisRejectedError
from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.services.analysis_text import verify_storable_text
from mesaiq.application.services.evidence_verifier import verify_evidence
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.application.use_cases.recover_stale_analyses import RecoverStaleAnalysesUseCase
from mesaiq.domain.exceptions import InvalidCharacterError
from mesaiq.domain.validation import ensure_storable_text

logger = logging.getLogger(__name__)

MAX_ERROR_SUMMARY_LENGTH = 500


def _summarize_error(exc: Exception) -> str:
    """Build a bounded, non-sensitive error summary.

    Provider errors carry adapter-controlled messages; any other exception, or a
    message that cannot be stored, is reduced to its class name so internals and
    review text never reach the database.
    """
    if isinstance(exc, LLMProviderError):
        message = str(exc)[:MAX_ERROR_SUMMARY_LENGTH]
        try:
            ensure_storable_text("error_summary", message)
        except InvalidCharacterError:
            return f"Unexpected error: {type(exc).__name__}"
        return message
    return f"Unexpected error: {type(exc).__name__}"


class ProcessPendingReviewsUseCase:
    """Analyze pending reviews of a restaurant for the active AI configuration.

    Per review: (1) a short transaction reserves it with a fresh ``attempt_id`` and
    commits, releasing every lock; (2) the LLM is called outside any transaction;
    (3) a second short transaction persists the outcome through a conditional UPDATE
    that only succeeds for the attempt that still owns the reservation.

    When the provider refuses for quota or credentials, the run stops: the review in
    progress gets its attempt back and the others are not touched.
    """

    def __init__(
        self,
        *,
        uow_factory: Callable[[], UnitOfWork],
        llm: LLMProvider,
        config: AnalysisConfig,
        max_attempts: int,
        processing_timeout_seconds: int,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._uow_factory = uow_factory
        self._llm = llm
        self._config = config
        self._max_attempts = max_attempts
        self._recovery = RecoverStaleAnalysesUseCase(uow_factory, processing_timeout_seconds)

    async def execute(self, *, restaurant_id: UUID, limit: int) -> ProcessPendingResult:
        """Process up to ``limit`` reviews and return outcome counters.

        Raises:
            RestaurantNotFoundError: the restaurant does not exist; nothing is changed.
        """
        if limit < 1:
            raise ValueError("limit must be at least 1")

        async with self._uow_factory() as uow:
            if await uow.restaurants.get_by_id(restaurant_id) is None:
                raise RestaurantNotFoundError(restaurant_id)

        recovered = await self._recovery.execute()
        reserved = completed = failed = discarded = released = 0
        stop_reason: StopReason | None = None
        attempted: set[UUID] = set()

        while reserved < limit and stop_reason is None:
            reservation = await self._reserve(restaurant_id, frozenset(attempted))
            if reservation is None:
                break
            reserved += 1
            attempted.add(reservation.review_id)

            try:
                outcome = await self._analyze_and_persist(reservation)
            except LLMRefusedError as exc:
                stop_reason = exc.reason
                outcome = await self._release(reservation, _summarize_error(exc))
                logger.warning("Analysis run stopped: %s", stop_reason)
            if outcome == "completed":
                completed += 1
            elif outcome == "failed":
                failed += 1
            elif outcome == "released":
                released += 1
            else:
                discarded += 1

        return ProcessPendingResult(
            recovered_stale=recovered,
            reserved=reserved,
            completed=completed,
            failed=failed,
            discarded=discarded,
            released=released,
            stop_reason=stop_reason,
        )

    async def _reserve(
        self, restaurant_id: UUID, exclude_review_ids: frozenset[UUID]
    ) -> ReservedAnalysis | None:
        async with self._uow_factory() as uow:
            reservation = await uow.analyses.reserve_next(
                restaurant_id=restaurant_id,
                config=self._config,
                max_attempts=self._max_attempts,
                attempt_id=uuid4(),
                now=datetime.now(UTC),
                exclude_review_ids=exclude_review_ids,
            )
            await uow.commit()
        return reservation

    async def _analyze_and_persist(self, reservation: ReservedAnalysis) -> str:
        """Call the LLM and verify its evidence outside any transaction, then persist."""
        try:
            result = await self._llm.analyze_review(reservation.content)
            verify_storable_text(result)
            verify_evidence(result, reservation.content)
        except LLMRefusedError:
            raise
        except Exception as exc:
            logger.warning(
                "Analysis failed for review %s (attempt %s): %s",
                reservation.review_id,
                reservation.attempt_id,
                type(exc).__name__,
            )
            return await self._persist_failure(reservation, _summarize_error(exc))

        try:
            async with self._uow_factory() as uow:
                accepted = await uow.analyses.complete(
                    analysis_id=reservation.analysis_id,
                    attempt_id=reservation.attempt_id,
                    result=result,
                    finished_at=datetime.now(UTC),
                )
                await uow.commit()
        except AnalysisRejectedError as exc:
            # General database failures are not caught: they must stop the batch.
            logger.warning("Analysis %s was not stored: %s", reservation.analysis_id, exc)
            return await self._persist_failure(reservation, str(exc))

        if not accepted:
            logger.warning(
                "Discarded late result for analysis %s: attempt %s lost its reservation",
                reservation.analysis_id,
                reservation.attempt_id,
            )
            return "discarded"
        return "completed"

    async def _release(self, reservation: ReservedAnalysis, error_summary: str) -> str:
        async with self._uow_factory() as uow:
            accepted = await uow.analyses.release(
                analysis_id=reservation.analysis_id,
                attempt_id=reservation.attempt_id,
                error_summary=error_summary,
            )
            await uow.commit()
        return "released" if accepted else "discarded"

    async def _persist_failure(self, reservation: ReservedAnalysis, error_summary: str) -> str:
        async with self._uow_factory() as uow:
            accepted = await uow.analyses.fail(
                analysis_id=reservation.analysis_id,
                attempt_id=reservation.attempt_id,
                error_summary=error_summary,
                finished_at=datetime.now(UTC),
            )
            await uow.commit()
        return "failed" if accepted else "discarded"
