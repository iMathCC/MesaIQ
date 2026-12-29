"""Calendar months, including the ends of the calendar."""

from datetime import UTC, datetime, timedelta

import pytest

from mesaiq.domain.exceptions import InvalidMonthError
from mesaiq.domain.month import Month


@pytest.mark.parametrize("text", ["0001-01", "2026-08", "2028-02", "9999-12"])
def test_reads_and_writes_the_same_text(text: str) -> None:
    assert str(Month.parse(text)) == text


@pytest.mark.parametrize(
    "text",
    [
        "",
        "2026",
        "2026-13",
        "2026-00",
        "0000-01",
        "2026-8",
        "26-08",
        "2026-08-01",
        "2026-08\n",
        " 2026-08",
        "10000-01",
        "-001-01",
        "٢٠٢٦-٠٨",
        "2026-08\x00",
        "agosto",
    ],
)
def test_refuses_anything_else_without_quoting_it(text: str) -> None:
    with pytest.raises(InvalidMonthError) as error:
        Month.parse(text)
    assert str(error.value) == "month must be written as YYYY-MM, from 0001-01 to 9999-12"


@pytest.mark.parametrize(
    ("text", "previous", "days"),
    [
        ("2026-08", "2026-07", 31),
        ("2027-01", "2026-12", 31),
        ("2028-02", "2028-01", 29),
        ("2026-02", "2026-01", 28),
        ("2100-02", "2100-01", 28),
    ],
)
def test_limits_and_previous_month(text: str, previous: str, days: int) -> None:
    month = Month.parse(text)
    assert str(month.previous) == previous
    assert month.end is not None
    assert month.end - month.start == timedelta(days=days)


def test_ends_of_the_calendar() -> None:
    first, last = Month.parse("0001-01"), Month.parse("9999-12")
    assert first.previous is None
    assert first.start == datetime.min.replace(tzinfo=UTC)
    assert last.end is None
    assert last.start == datetime(9999, 12, 1, tzinfo=UTC)
