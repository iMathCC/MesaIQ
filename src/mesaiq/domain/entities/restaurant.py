"""Restaurant domain entity."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID, uuid4

from mesaiq.domain.exceptions import EmptyFieldError, FieldTooLongError, InvalidCharacterError

MAX_RESTAURANT_NAME_LENGTH = 255


@dataclass(frozen=True)
class Restaurant:
    """Represents a restaurant in MesaIQ."""

    name: str
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise EmptyFieldError("Restaurant name cannot be empty")
        if len(self.name) > MAX_RESTAURANT_NAME_LENGTH:
            raise FieldTooLongError("name", MAX_RESTAURANT_NAME_LENGTH, len(self.name))
        # Neither the null character nor lone surrogates can be stored as UTF-8 text.
        if any(char == "\x00" or "\ud800" <= char <= "\udfff" for char in self.name):
            raise InvalidCharacterError("Restaurant name contains an invalid character")
