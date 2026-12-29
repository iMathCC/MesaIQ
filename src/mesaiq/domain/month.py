"""A calendar month in UTC."""

import re
from dataclasses import dataclass
from datetime import MAXYEAR, UTC, datetime

from mesaiq.domain.exceptions import InvalidMonthError

_FORMAT = re.compile(r"([0-9]{4})-([0-9]{2})")


@dataclass(frozen=True, order=True)
class Month:
    """Any month that a review date can have, from 0001-01 to 9999-12."""

    year: int
    month: int

    def __post_init__(self) -> None:
        if not (1 <= self.year <= MAXYEAR and 1 <= self.month <= 12):
            raise InvalidMonthError

    @classmethod
    def parse(cls, text: str) -> "Month":
        """Read YYYY-MM or raise InvalidMonthError."""
        match = _FORMAT.fullmatch(text)
        if match is None:
            raise InvalidMonthError
        return cls(int(match[1]), int(match[2]))

    @property
    def previous(self) -> "Month | None":
        """The month before, or None for the first one of the calendar."""
        if self.month > 1:
            return Month(self.year, self.month - 1)
        return Month(self.year - 1, 12) if self.year > 1 else None

    @property
    def start(self) -> datetime:
        """First instant of the month."""
        return datetime(self.year, self.month, 1, tzinfo=UTC)

    @property
    def end(self) -> datetime | None:
        """First instant after the month, or None when the calendar ends with it."""
        if self.month < 12:
            return datetime(self.year, self.month + 1, 1, tzinfo=UTC)
        return datetime(self.year + 1, 1, 1, tzinfo=UTC) if self.year < MAXYEAR else None

    def __str__(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"
