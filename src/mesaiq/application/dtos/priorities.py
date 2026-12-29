"""Typed DTOs for the monthly report of what customers criticize most."""

from dataclasses import dataclass, field

from mesaiq.application.services.trend import Trend
from mesaiq.domain.entities.review import Review
from mesaiq.domain.enums import AspectCategory
from mesaiq.domain.month import Month


@dataclass(frozen=True)
class MonthCount:
    """Reviews published in a month, and how many the active configuration analyzed."""

    month: Month
    reviews: int = 0
    analyzed: int = 0

    @property
    def without_analysis(self) -> int:
        return self.reviews - self.analyzed


@dataclass(frozen=True)
class Criticism:
    """Reviews of one month with a negative aspect of the category, each counted once."""

    category: AspectCategory
    reviews: int
    percentage: float
    average_rating: float


@dataclass(frozen=True)
class CriticismEvidence:
    """A review that criticizes the category, with the excerpts that say so."""

    review: Review
    excerpts: list[str]


@dataclass(frozen=True)
class CategoryReport:
    """One category in the month and in the previous one.

    A percentage is None when nothing was analyzed in that month.
    """

    category: AspectCategory
    reviews: int
    percentage: float
    average_rating: float | None
    previous_reviews: int
    previous_percentage: float | None
    trend: Trend
    evidence: list[CriticismEvidence]


@dataclass(frozen=True)
class PriorityReport:
    """The report. ``month`` is None only for a restaurant without reviews."""

    month: MonthCount | None
    previous_month: MonthCount | None = None
    warnings: list[str] = field(default_factory=list)
    priorities: list[CategoryReport] = field(default_factory=list)
    other: CategoryReport | None = None
    without_criticism: list[CategoryReport] = field(default_factory=list)
