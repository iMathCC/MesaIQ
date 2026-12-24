"""ReviewAnalysis and ReviewAspect domain entities."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from mesaiq.domain.enums import AnalysisStatus, AspectCategory, Sentiment


@dataclass(frozen=True)
class ReviewAspect:
    """A granular aspect extracted from a review, with its supporting evidence."""

    category: AspectCategory
    sentiment: Sentiment
    evidence: str
    id: UUID = field(default_factory=uuid4)


@dataclass
class ReviewAnalysis:
    """One LLM analysis attempt of a review under a given AI configuration.

    The tuple ``(review_id, provider_name, model_name, prompt_version)`` is unique.
    ``attempt_id`` fences stale attempts: only the attempt holding the current
    ``attempt_id`` while in PROCESSING may persist a result.
    """

    review_id: UUID
    provider_name: str
    model_name: str
    prompt_version: str
    status: AnalysisStatus = AnalysisStatus.PENDING
    id: UUID = field(default_factory=uuid4)
    overall_sentiment: Sentiment | None = None
    summary: str | None = None
    aspects: list[ReviewAspect] = field(default_factory=list)
    attempt_count: int = 0
    attempt_id: UUID | None = None
    error_summary: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
