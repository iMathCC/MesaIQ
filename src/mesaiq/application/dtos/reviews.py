"""DTOs for reading reviews."""

from dataclasses import dataclass

from mesaiq.domain.entities.review import Review
from mesaiq.domain.entities.review_analysis import ReviewAnalysis


@dataclass(frozen=True)
class ReviewWithAnalysis:
    """A review and its analysis for the active AI configuration, if any."""

    review: Review
    analysis: ReviewAnalysis | None


@dataclass(frozen=True)
class ReviewPage:
    """One page of the reviews of a restaurant."""

    items: list[ReviewWithAnalysis]
    total: int
    limit: int
    offset: int
