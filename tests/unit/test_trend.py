"""Trend between two months, against values worked out outside this code."""

import pytest

from mesaiq.application.services.trend import Trend, TrendDirection, compare_months


@pytest.mark.parametrize(
    ("current", "previous", "difference", "lower", "upper", "direction"),
    [
        ((11, 31), (3, 31), 25.8, 4.9, 44.5, TrendDirection.UP),
        ((2, 30), (11, 31), -28.8, -47.0, -8.3, TrendDirection.DOWN),
        ((6, 30), (4, 31), 7.1, -12.0, 26.1, TrendDirection.NO_CLEAR_CHANGE),
        ((0, 28), (5, 31), -16.1, -32.6, -1.1, TrendDirection.DOWN),
        ((0, 31), (4, 31), -12.9, -28.9, 0.6, TrendDirection.NO_CLEAR_CHANGE),
    ],
)
def test_known_intervals(
    current: tuple[int, int],
    previous: tuple[int, int],
    difference: float,
    lower: float,
    upper: float,
    direction: TrendDirection,
) -> None:
    trend = compare_months(
        count=current[0],
        total=current[1],
        previous_count=previous[0],
        previous_total=previous[1],
    )
    assert trend.direction == direction
    # The expected values have one decimal place.
    assert trend.difference == pytest.approx(difference, abs=0.0501)
    assert trend.lower == pytest.approx(lower, abs=0.0501)
    assert trend.upper == pytest.approx(upper, abs=0.0501)


@pytest.mark.parametrize(
    ("total", "previous_total", "comparable"),
    [(20, 20, True), (19, 20, False), (20, 19, False), (19, 19, False), (0, 0, False)],
)
def test_needs_twenty_analyzed_reviews_in_both_months(
    total: int, previous_total: int, comparable: bool
) -> None:
    trend = compare_months(
        count=total, total=total, previous_count=0, previous_total=previous_total
    )
    if comparable:
        assert trend.direction == TrendDirection.UP
    else:
        assert trend == Trend(TrendDirection.NOT_COMPARABLE)


@pytest.mark.parametrize("count", [0, 20])
def test_equal_extremes_have_a_symmetric_interval_around_zero(count: int) -> None:
    trend = compare_months(count=count, total=20, previous_count=count, previous_total=20)
    assert trend.direction == TrendDirection.NO_CLEAR_CHANGE
    assert trend.difference == 0
    assert trend.lower is not None and trend.upper is not None
    assert trend.lower == pytest.approx(-trend.upper)
    assert trend.lower < 0


def test_swapping_the_months_mirrors_the_result() -> None:
    up = compare_months(count=11, total=31, previous_count=3, previous_total=31)
    down = compare_months(count=3, total=31, previous_count=11, previous_total=31)
    assert (up.direction, down.direction) == (TrendDirection.UP, TrendDirection.DOWN)
    assert up.lower is not None and down.upper is not None
    assert up.lower == pytest.approx(-down.upper)
