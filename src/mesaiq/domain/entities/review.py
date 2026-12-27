"""Review domain entity."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from mesaiq.domain.exceptions import (
    DateOutOfRangeError,
    EmptyFieldError,
    FieldTooLongError,
    InvalidRatingError,
)
from mesaiq.domain.validation import ensure_storable_text

MAX_SOURCE_SYSTEM_LENGTH = 50
MAX_EXTERNAL_ID_LENGTH = 255
# The first and last instants of datetime mean -infinity and infinity to the database.
_INFINITE_DATES = (datetime.min.replace(tzinfo=UTC), datetime.max.replace(tzinfo=UTC))


@dataclass(frozen=True)
class Review:
    """Represents a customer review belonging to a restaurant."""

    restaurant_id: UUID
    source_system: str
    external_id: str
    rating: int
    content: str
    reviewed_at: datetime
    id: UUID = field(default_factory=uuid4)
    imported_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        if not self.source_system or not self.source_system.strip():
            raise EmptyFieldError("source_system cannot be empty")
        if not self.external_id or not self.external_id.strip():
            raise EmptyFieldError("external_id cannot be empty")
        if not self.content or not self.content.strip():
            raise EmptyFieldError("content cannot be empty")
        if len(self.source_system) > MAX_SOURCE_SYSTEM_LENGTH:
            raise FieldTooLongError(
                "source_system", MAX_SOURCE_SYSTEM_LENGTH, len(self.source_system)
            )
        if len(self.external_id) > MAX_EXTERNAL_ID_LENGTH:
            raise FieldTooLongError("external_id", MAX_EXTERNAL_ID_LENGTH, len(self.external_id))
        ensure_storable_text("source_system", self.source_system)
        ensure_storable_text("external_id", self.external_id)
        ensure_storable_text("content", self.content)
        if self.rating < 1 or self.rating > 5:
            raise InvalidRatingError(f"Rating must be between 1 and 5, got {self.rating}")
        # Ensure reviewed_at is timezone-aware; if naive, assume UTC
        if self.reviewed_at.tzinfo is None:
            object.__setattr__(self, "reviewed_at", self.reviewed_at.replace(tzinfo=UTC))
        # Dates are stored in UTC; near years 1 and 9999 the offset can push them out of range.
        try:
            reviewed_at_utc = self.reviewed_at.astimezone(UTC)
        except OverflowError as exc:
            raise DateOutOfRangeError("reviewed_at") from exc
        if reviewed_at_utc in _INFINITE_DATES:
            raise DateOutOfRangeError("reviewed_at")
        if self.imported_at.tzinfo is None:
            object.__setattr__(self, "imported_at", self.imported_at.replace(tzinfo=UTC))

    @property
    def logical_key(self) -> tuple[UUID, str, str]:
        """Composite logical uniqueness key."""
        return (self.restaurant_id, self.source_system, self.external_id)
