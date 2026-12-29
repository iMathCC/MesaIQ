"""Whether the share of reviews with a criticism changed between two months.

Newcombe's interval for the difference of two proportions, built from Wilson's limits and
without continuity correction. It says nothing about the cause of a change.
"""

from dataclasses import dataclass
from enum import StrEnum
from math import hypot, sqrt
from statistics import NormalDist

MIN_ANALYZED = 20  # reviews in a month; with fewer, the interval is too wide to be useful

_Z = NormalDist().inv_cdf(0.975)  # two-sided 95%


class TrendDirection(StrEnum):
    """Conclusion of the comparison. NO_CLEAR_CHANGE does not mean that nothing changed."""

    UP = "up"
    DOWN = "down"
    NO_CLEAR_CHANGE = "no_clear_change"
    NOT_COMPARABLE = "not_comparable"


@dataclass(frozen=True)
class Trend:
    """Difference and its 95% interval, in percentage points. None when not comparable."""

    direction: TrendDirection
    difference: float | None = None
    lower: float | None = None
    upper: float | None = None


def _wilson(count: int, total: int) -> tuple[float, float]:
    """95% limits of one proportion."""
    share = count / total
    center = share + _Z**2 / (2 * total)
    margin = _Z * sqrt(share * (1 - share) / total + _Z**2 / (4 * total**2))
    scale = 1 + _Z**2 / total
    return (center - margin) / scale, (center + margin) / scale


def compare_months(*, count: int, total: int, previous_count: int, previous_total: int) -> Trend:
    """Compare ``count / total`` with the previous month."""
    if min(total, previous_total) < MIN_ANALYZED:
        return Trend(TrendDirection.NOT_COMPARABLE)
    share, previous = count / total, previous_count / previous_total
    low, high = _wilson(count, total)
    previous_low, previous_high = _wilson(previous_count, previous_total)
    difference = share - previous
    lower = difference - hypot(share - low, previous_high - previous)
    upper = difference + hypot(high - share, previous - previous_low)
    if lower > 0:
        direction = TrendDirection.UP
    elif upper < 0:
        direction = TrendDirection.DOWN
    else:
        direction = TrendDirection.NO_CLEAR_CHANGE
    return Trend(direction, 100 * difference, 100 * lower, 100 * upper)
