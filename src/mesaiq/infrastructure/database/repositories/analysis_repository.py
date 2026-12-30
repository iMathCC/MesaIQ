"""SQLAlchemy implementation of AnalysisRepository (reservation + attempt fencing)."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import CursorResult, select, true, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from mesaiq.application.dtos.analysis import AnalysisConfig, AnalysisResult, ReservedAnalysis
from mesaiq.application.ports.repositories import AnalysisRejectedError
from mesaiq.domain.entities.review_analysis import ReviewAnalysis as AnalysisEntity
from mesaiq.domain.entities.review_analysis import ReviewAspect as AspectEntity
from mesaiq.domain.enums import AnalysisStatus, AspectCategory, Sentiment
from mesaiq.infrastructure.database.models import Review as ReviewModel
from mesaiq.infrastructure.database.models import ReviewAnalysis as AnalysisModel
from mesaiq.infrastructure.database.models import ReviewAspect as AspectModel
from mesaiq.infrastructure.database.repositories.analysis_join import execute_with_analyses

_PROCESSING = AnalysisStatus.PROCESSING.value
# SQLSTATE classes caused by the data itself: data exception and integrity violation.
_DATA_ERROR_CLASSES = ("22", "23")


def to_analysis_entity(model: AnalysisModel, aspects: Sequence[AspectModel]) -> AnalysisEntity:
    """Map an analysis row and its aspect rows to the domain entity."""
    return AnalysisEntity(
        id=model.id,
        review_id=model.review_id,
        provider_name=model.provider_name,
        model_name=model.model_name,
        prompt_version=model.prompt_version,
        status=AnalysisStatus(model.status),
        overall_sentiment=Sentiment(model.overall_sentiment) if model.overall_sentiment else None,
        summary=model.summary,
        aspects=[
            AspectEntity(
                id=a.id,
                category=AspectCategory(a.category),
                sentiment=Sentiment(a.sentiment),
                evidence=a.evidence,
            )
            for a in aspects
        ],
        attempt_count=model.attempt_count,
        attempt_id=model.attempt_id,
        error_summary=model.error_summary,
        started_at=model.started_at,
        finished_at=model.finished_at,
        created_at=model.created_at,
    )


class SqlAlchemyAnalysisRepository:
    """Repository adapter for ReviewAnalysis persistence."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def reserve_next(
        self,
        *,
        restaurant_id: UUID,
        config: AnalysisConfig,
        max_attempts: int,
        attempt_id: UUID,
        now: datetime,
        exclude_review_ids: frozenset[UUID] = frozenset(),
    ) -> ReservedAnalysis | None:
        """Lock one eligible review and set its analysis to PROCESSING.

        The review is chosen from a snapshot taken before its row lock, so another
        transaction may have reserved it in between. Its analysis is therefore read again
        under the lock, by a new statement that sees what was committed (this relies on
        READ COMMITTED). Every reservation needs that lock, so the second answer is final.
        """
        active_config = (
            (AnalysisModel.provider_name == config.provider_name)
            & (AnalysisModel.model_name == config.model_name)
            & (AnalysisModel.prompt_version == config.prompt_version)
        )
        can_be_retried = (AnalysisModel.status == AnalysisStatus.PENDING.value) | (
            (AnalysisModel.status == AnalysisStatus.FAILED.value)
            & (AnalysisModel.attempt_count < max_attempts)
        )

        # Each round reserves, finds nothing, or excludes one more review: it always ends.
        excluded = set(exclude_review_ids)
        while True:
            choice = (
                select(ReviewModel.id, ReviewModel.content)
                .outerjoin(
                    AnalysisModel, (AnalysisModel.review_id == ReviewModel.id) & active_config
                )
                .where(
                    ReviewModel.restaurant_id == restaurant_id,
                    ReviewModel.id.not_in(excluded) if excluded else true(),
                    AnalysisModel.id.is_(None) | can_be_retried,
                )
                .order_by(ReviewModel.reviewed_at.asc(), ReviewModel.id.asc())
                .limit(1)
                .with_for_update(of=ReviewModel, skip_locked=True)
            )
            chosen = (await execute_with_analyses(self._session, choice)).first()
            if chosen is None:
                return None
            review_id, content = chosen

            current = (
                await self._session.execute(
                    select(AnalysisModel.id, AnalysisModel.attempt_count, can_be_retried).where(
                        AnalysisModel.review_id == review_id, active_config
                    )
                )
            ).first()
            if current is None:
                analysis_id, current_attempts = None, 0
                break
            analysis_id, current_attempts, still_eligible = current
            if still_eligible:
                break
            excluded.add(review_id)

        if analysis_id is None:
            model = AnalysisModel(
                review_id=review_id,
                provider_name=config.provider_name,
                model_name=config.model_name,
                prompt_version=config.prompt_version,
                status=_PROCESSING,
                attempt_count=1,
                attempt_id=attempt_id,
                started_at=now,
            )
            self._session.add(model)
            await self._session.flush()
            return ReservedAnalysis(
                analysis_id=model.id,
                review_id=review_id,
                content=content,
                attempt_id=attempt_id,
                attempt_count=1,
            )

        new_count = current_attempts + 1
        await self._session.execute(
            update(AnalysisModel)
            .where(AnalysisModel.id == analysis_id)
            .values(
                status=_PROCESSING,
                attempt_id=attempt_id,
                attempt_count=new_count,
                started_at=now,
                finished_at=None,
                error_summary=None,
            )
        )
        return ReservedAnalysis(
            analysis_id=analysis_id,
            review_id=review_id,
            content=content,
            attempt_id=attempt_id,
            attempt_count=new_count,
        )

    async def complete(
        self,
        *,
        analysis_id: UUID,
        attempt_id: UUID,
        result: AnalysisResult,
        finished_at: datetime,
    ) -> bool:
        """Conditionally persist COMPLETED plus aspects; False if fenced out."""
        try:
            return await self._complete(
                analysis_id=analysis_id,
                attempt_id=attempt_id,
                result=result,
                finished_at=finished_at,
            )
        except DBAPIError as exc:
            sqlstate = getattr(exc.orig, "sqlstate", None) or ""
            if not sqlstate.startswith(_DATA_ERROR_CLASSES):
                raise
            # Only the code is exposed: the database message carries SQL and review text.
            raise AnalysisRejectedError(
                f"The database rejected the analysis (SQLSTATE {sqlstate})"
            ) from exc

    async def _complete(
        self,
        *,
        analysis_id: UUID,
        attempt_id: UUID,
        result: AnalysisResult,
        finished_at: datetime,
    ) -> bool:
        stmt = (
            update(AnalysisModel)
            .where(
                AnalysisModel.id == analysis_id,
                AnalysisModel.attempt_id == attempt_id,
                AnalysisModel.status == _PROCESSING,
            )
            .values(
                status=AnalysisStatus.COMPLETED.value,
                overall_sentiment=result.overall_sentiment.value,
                summary=result.summary,
                error_summary=None,
                finished_at=finished_at,
            )
        )
        outcome: CursorResult[tuple[()]] = await self._session.execute(stmt)  # type: ignore[assignment]
        if outcome.rowcount != 1:
            return False

        self._session.add_all(
            AspectModel(
                analysis_id=analysis_id,
                category=aspect.category.value,
                sentiment=aspect.sentiment.value,
                evidence=aspect.evidence,
            )
            for aspect in result.aspects
        )
        await self._session.flush()
        return True

    async def fail(
        self,
        *,
        analysis_id: UUID,
        attempt_id: UUID,
        error_summary: str,
        finished_at: datetime,
    ) -> bool:
        """Conditionally mark FAILED; False if fenced out."""
        stmt = (
            update(AnalysisModel)
            .where(
                AnalysisModel.id == analysis_id,
                AnalysisModel.attempt_id == attempt_id,
                AnalysisModel.status == _PROCESSING,
            )
            .values(
                status=AnalysisStatus.FAILED.value,
                error_summary=error_summary,
                finished_at=finished_at,
            )
        )
        outcome: CursorResult[tuple[()]] = await self._session.execute(stmt)  # type: ignore[assignment]
        return outcome.rowcount == 1

    async def release(self, *, analysis_id: UUID, attempt_id: UUID, error_summary: str) -> bool:
        """Conditionally undo the reservation; False if fenced out."""
        stmt = (
            update(AnalysisModel)
            .where(
                AnalysisModel.id == analysis_id,
                AnalysisModel.attempt_id == attempt_id,
                AnalysisModel.status == _PROCESSING,
            )
            .values(
                status=AnalysisStatus.PENDING.value,
                attempt_count=AnalysisModel.attempt_count - 1,
                attempt_id=None,
                started_at=None,
                error_summary=error_summary,
            )
        )
        outcome: CursorResult[tuple[()]] = await self._session.execute(stmt)  # type: ignore[assignment]
        return outcome.rowcount == 1

    async def fail_stale_processing(
        self,
        *,
        stale_before: datetime,
        error_summary: str,
        finished_at: datetime,
    ) -> int:
        """Mark abandoned PROCESSING analyses as FAILED in one UPDATE."""
        stmt = (
            update(AnalysisModel)
            .where(
                AnalysisModel.status == _PROCESSING,
                AnalysisModel.started_at < stale_before,
            )
            .values(
                status=AnalysisStatus.FAILED.value,
                error_summary=error_summary,
                finished_at=finished_at,
            )
        )
        outcome: CursorResult[tuple[()]] = await self._session.execute(stmt)  # type: ignore[assignment]
        return outcome.rowcount

    async def get_current(
        self,
        *,
        review_id: UUID,
        config: AnalysisConfig,
    ) -> AnalysisEntity | None:
        """Return the analysis for the active configuration, with its aspects."""
        stmt = select(AnalysisModel).where(
            AnalysisModel.review_id == review_id,
            AnalysisModel.provider_name == config.provider_name,
            AnalysisModel.model_name == config.model_name,
            AnalysisModel.prompt_version == config.prompt_version,
        )
        model = (await self._session.execute(stmt)).scalar_one_or_none()
        if model is None:
            return None

        aspect_rows = (
            (
                await self._session.execute(
                    select(AspectModel)
                    .where(AspectModel.analysis_id == model.id)
                    .order_by(AspectModel.category, AspectModel.id)
                )
            )
            .scalars()
            .all()
        )
        return to_analysis_entity(model, aspect_rows)
