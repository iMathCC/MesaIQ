"""In-memory test doubles for the analysis flow."""

from datetime import datetime
from uuid import UUID

from mesaiq.application.dtos.analysis import AnalysisConfig, AnalysisResult, ReservedAnalysis
from mesaiq.domain.entities.review import Review
from mesaiq.domain.entities.review_analysis import ReviewAnalysis, ReviewAspect
from mesaiq.domain.enums import AnalysisStatus


class FakeAnalysisRepository:
    """Mimics SqlAlchemyAnalysisRepository semantics (eligibility + fencing)."""

    def __init__(self, reviews: list[Review] | None = None) -> None:
        self.reviews: list[Review] = list(reviews or [])
        self.analyses: dict[tuple[UUID, str, str, str], ReviewAnalysis] = {}

    def _key(self, review_id: UUID, config: AnalysisConfig) -> tuple[UUID, str, str, str]:
        return (review_id, config.provider_name, config.model_name, config.prompt_version)

    def by_id(self, analysis_id: UUID) -> ReviewAnalysis:
        return next(a for a in self.analyses.values() if a.id == analysis_id)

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
        for review in sorted(self.reviews, key=lambda r: r.reviewed_at):
            if review.restaurant_id != restaurant_id or review.id in exclude_review_ids:
                continue
            analysis = self.analyses.get(self._key(review.id, config))
            eligible = (
                analysis is None
                or analysis.status == AnalysisStatus.PENDING
                or (
                    analysis.status == AnalysisStatus.FAILED
                    and analysis.attempt_count < max_attempts
                )
            )
            if not eligible:
                continue
            if analysis is None:
                analysis = ReviewAnalysis(
                    review_id=review.id,
                    provider_name=config.provider_name,
                    model_name=config.model_name,
                    prompt_version=config.prompt_version,
                )
                self.analyses[self._key(review.id, config)] = analysis
            analysis.status = AnalysisStatus.PROCESSING
            analysis.attempt_id = attempt_id
            analysis.attempt_count += 1
            analysis.started_at = now
            analysis.finished_at = None
            analysis.error_summary = None
            return ReservedAnalysis(
                analysis_id=analysis.id,
                review_id=review.id,
                content=review.content,
                attempt_id=attempt_id,
                attempt_count=analysis.attempt_count,
            )
        return None

    def _owns(self, analysis_id: UUID, attempt_id: UUID) -> ReviewAnalysis | None:
        analysis = self.by_id(analysis_id)
        if analysis.attempt_id == attempt_id and analysis.status == AnalysisStatus.PROCESSING:
            return analysis
        return None

    async def complete(
        self,
        *,
        analysis_id: UUID,
        attempt_id: UUID,
        result: AnalysisResult,
        finished_at: datetime,
    ) -> bool:
        analysis = self._owns(analysis_id, attempt_id)
        if analysis is None:
            return False
        analysis.status = AnalysisStatus.COMPLETED
        analysis.overall_sentiment = result.overall_sentiment
        analysis.summary = result.summary
        analysis.aspects = [
            ReviewAspect(category=a.category, sentiment=a.sentiment, evidence=a.evidence)
            for a in result.aspects
        ]
        analysis.finished_at = finished_at
        return True

    async def fail(
        self,
        *,
        analysis_id: UUID,
        attempt_id: UUID,
        error_summary: str,
        finished_at: datetime,
    ) -> bool:
        analysis = self._owns(analysis_id, attempt_id)
        if analysis is None:
            return False
        analysis.status = AnalysisStatus.FAILED
        analysis.error_summary = error_summary
        analysis.finished_at = finished_at
        return True

    async def release(self, *, analysis_id: UUID, attempt_id: UUID, error_summary: str) -> bool:
        analysis = self._owns(analysis_id, attempt_id)
        if analysis is None:
            return False
        analysis.status = AnalysisStatus.PENDING
        analysis.attempt_count -= 1
        analysis.attempt_id = None
        analysis.started_at = None
        analysis.error_summary = error_summary
        return True

    async def fail_stale_processing(
        self,
        *,
        stale_before: datetime,
        error_summary: str,
        finished_at: datetime,
    ) -> int:
        count = 0
        for analysis in self.analyses.values():
            if (
                analysis.status == AnalysisStatus.PROCESSING
                and analysis.started_at is not None
                and analysis.started_at < stale_before
            ):
                analysis.status = AnalysisStatus.FAILED
                analysis.error_summary = error_summary
                analysis.finished_at = finished_at
                count += 1
        return count

    async def get_current(
        self,
        *,
        review_id: UUID,
        config: AnalysisConfig,
    ) -> ReviewAnalysis | None:
        return self.analyses.get(self._key(review_id, config))
