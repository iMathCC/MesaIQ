"""Repository ports (contracts) for MesaIQ data access."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from mesaiq.application.dtos.analysis import AnalysisConfig, AnalysisResult, ReservedAnalysis
from mesaiq.application.dtos.answers import (
    Coverage,
    IssueStatistics,
    Period,
    ReviewStatistics,
)
from mesaiq.application.dtos.embeddings import (
    EmbeddingModel,
    PendingReview,
    ReviewVector,
    SearchHit,
)
from mesaiq.application.dtos.priorities import Criticism, CriticismEvidence, MonthCount
from mesaiq.application.dtos.reviews import ReviewWithAnalysis
from mesaiq.domain.entities.import_job import ImportJob
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.entities.review import Review
from mesaiq.domain.entities.review_analysis import ReviewAnalysis
from mesaiq.domain.enums import AspectCategory
from mesaiq.domain.month import Month


class AnalysisRejectedError(Exception):
    """The database is working, but refused the data of one analysis."""


class RestaurantRepository(Protocol):
    """Port for Restaurant persistence operations."""

    async def create(self, restaurant: Restaurant) -> Restaurant:
        """Persist a new restaurant."""
        ...

    async def get_by_id(self, restaurant_id: UUID) -> Restaurant | None:
        """Fetch a restaurant by its UUID, or None if not found."""
        ...

    async def count(self) -> int:
        """Count the restaurants."""
        ...

    async def list_page(self, *, limit: int, offset: int) -> list[Restaurant]:
        """List one page, by creation date and then by id."""
        ...


class ReviewRepository(Protocol):
    """Port for Review persistence operations."""

    async def insert_many_if_not_exists(
        self,
        reviews: list[Review],
    ) -> tuple[int, int]:
        """Atomically insert reviews using PostgreSQL ON CONFLICT DO NOTHING.

        Returns:
            tuple[int, int]: (inserted_count, skipped_count)
        """
        ...

    async def count_by_restaurant(self, restaurant_id: UUID) -> int:
        """Count the reviews of a restaurant."""
        ...

    async def find(self, *, restaurant_id: UUID, review_id: UUID) -> Review | None:
        """Fetch a review by id, or None if the restaurant does not have it."""
        ...

    async def find_by_external_id(
        self, *, restaurant_id: UUID, source_system: str, external_id: str
    ) -> Review | None:
        """Fetch a review by its original identifier, or None if the restaurant lacks it."""
        ...

    async def list_with_analysis(
        self,
        *,
        restaurant_id: UUID,
        config: AnalysisConfig,
        limit: int,
        offset: int,
    ) -> list[ReviewWithAnalysis]:
        """List one page of reviews, newest first, ties broken by id.

        Each review carries only its analysis for ``config``, or None. The number of
        queries must not depend on the page size.
        """
        ...


class ImportJobRepository(Protocol):
    """Port for ImportJob persistence operations."""

    async def create(self, job: ImportJob) -> ImportJob:
        """Persist a new ImportJob record."""
        ...

    async def update(self, job: ImportJob) -> ImportJob:
        """Update an existing ImportJob record."""
        ...

    async def get_by_id(self, job_id: UUID) -> ImportJob | None:
        """Fetch an ImportJob by its UUID."""
        ...

    async def fail_stale_processing(
        self,
        *,
        stale_before: datetime,
        error_summary: str,
        finished_at: datetime,
    ) -> int:
        """Mark PROCESSING jobs started before ``stale_before`` as FAILED.

        Returns:
            int: number of jobs transitioned to FAILED.
        """
        ...


class AnalysisRepository(Protocol):
    """Port for ReviewAnalysis persistence with attempt fencing."""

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
        """Atomically reserve one eligible review for the active configuration.

        Eligible: never analyzed, PENDING, or FAILED with attempt_count < max_attempts.
        Eligibility must hold once the review is locked: a review reserved by another
        transaction in the meantime is skipped for the next one.
        Row-locks the review (FOR UPDATE SKIP LOCKED), sets the analysis to PROCESSING
        with the new ``attempt_id`` and increments ``attempt_count``. The caller must
        commit before any external call. ``exclude_review_ids`` skips reviews already
        attempted in the current run, so a failure is never retried within the same run.
        """
        ...

    async def complete(
        self,
        *,
        analysis_id: UUID,
        attempt_id: UUID,
        result: AnalysisResult,
        finished_at: datetime,
    ) -> bool:
        """Persist a COMPLETED result only if attempt_id matches and status is PROCESSING.

        Returns False (and persists nothing) when the attempt lost its reservation.

        Raises:
            AnalysisRejectedError: the data of this analysis was refused. Any other
                error is a general database failure. The transaction must be rolled back.
        """
        ...

    async def fail(
        self,
        *,
        analysis_id: UUID,
        attempt_id: UUID,
        error_summary: str,
        finished_at: datetime,
    ) -> bool:
        """Mark FAILED under the same fencing condition as ``complete``."""
        ...

    async def release(self, *, analysis_id: UUID, attempt_id: UUID, error_summary: str) -> bool:
        """Give the attempt back: PENDING again, with one attempt less.

        Uses the same fencing condition as ``complete``, so it never touches the
        reservation of another attempt.
        """
        ...

    async def fail_stale_processing(
        self,
        *,
        stale_before: datetime,
        error_summary: str,
        finished_at: datetime,
    ) -> int:
        """Mark PROCESSING analyses started before ``stale_before`` as FAILED."""
        ...

    async def get_current(
        self,
        *,
        review_id: UUID,
        config: AnalysisConfig,
    ) -> ReviewAnalysis | None:
        """Return the analysis (with aspects) matching the active configuration."""
        ...


class EmbeddingRepository(Protocol):
    """Port for review vectors. A review has at most one, of one model and revision."""

    async def list_pending(
        self, *, restaurant_id: UUID, model: EmbeddingModel, limit: int
    ) -> list[PendingReview]:
        """List reviews of the restaurant without a vector of ``model``, in a fixed order."""
        ...

    async def count_pending(self, *, restaurant_id: UUID, model: EmbeddingModel) -> int:
        """Count the reviews of the restaurant without a vector of ``model``."""
        ...

    async def save_many(self, *, vectors: Sequence[ReviewVector], model: EmbeddingModel) -> int:
        """Store the vectors, replacing those of another model or revision.

        A vector that already exists for ``model`` is kept, so concurrent runs over the
        same reviews neither fail nor duplicate. Returns how many were written.
        """
        ...

    async def search(
        self, *, restaurant_id: UUID, model: EmbeddingModel, vector: list[float], limit: int
    ) -> list[SearchHit]:
        """Return the reviews of the restaurant closest to ``vector``, closest first.

        The restaurant and the model must be filtered in the query, before ordering and
        limiting: reviews of another restaurant can never appear or take a place.
        """
        ...


class StatisticsRepository(Protocol):
    """Port for numbers computed in SQL, always within one restaurant.

    Only COMPLETED analyses of the active configuration count as analyzed.
    """

    async def review_statistics(
        self, *, restaurant_id: UUID, config: AnalysisConfig, period: Period
    ) -> ReviewStatistics:
        """Count the reviews of the period by rating and by sentiment."""
        ...

    async def top_issues(
        self, *, restaurant_id: UUID, config: AnalysisConfig, period: Period, limit: int
    ) -> IssueStatistics:
        """Count the reviews with a negative aspect of each category."""
        ...

    async def coverage(
        self, *, restaurant_id: UUID, config: AnalysisConfig, model: EmbeddingModel
    ) -> Coverage:
        """Count the reviews, and those without an analysis or a vector."""
        ...


class PriorityRepository(Protocol):
    """Port for the monthly report, always within one restaurant.

    Only COMPLETED analyses of the active configuration count as analyzed.
    """

    async def use_snapshot(self) -> None:
        """Make the whole transaction see the database as it is now.

        Must come before any other query of the unit of work.
        """
        ...

    async def months(self, *, restaurant_id: UUID, config: AnalysisConfig) -> list[MonthCount]:
        """Count the reviews of each month that has any, newest month first."""
        ...

    async def criticisms(
        self, *, restaurant_id: UUID, config: AnalysisConfig, count: MonthCount
    ) -> list[Criticism]:
        """Count the reviews of the month that criticize each category.

        Order: more reviews, lower average rating of them, order of AspectCategory.
        """
        ...

    async def evidence(
        self, *, restaurant_id: UUID, config: AnalysisConfig, month: Month, limit: int
    ) -> dict[AspectCategory, list[CriticismEvidence]]:
        """Return up to ``limit`` reviews per category: lowest rating, newest, then id."""
        ...
