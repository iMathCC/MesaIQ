"""Domain exceptions for MesaIQ.

These exceptions are pure Python and do not depend on external libraries.
"""


class DomainException(Exception):
    """Base exception for all domain-level validation and rule failures."""


class InvalidRatingError(DomainException):
    """Raised when a review rating is outside the range 1-5."""


class EmptyFieldError(DomainException):
    """Raised when a mandatory review or entity field is empty."""


class FieldTooLongError(DomainException):
    """Raised when a field exceeds its maximum allowed length."""

    def __init__(self, field: str, max_length: int, actual_length: int) -> None:
        super().__init__(f"{field} must be at most {max_length} characters, got {actual_length}")
        self.field = field
        self.max_length = max_length


class InvalidCharacterError(DomainException):
    """Raised when a text field contains a character that cannot be stored."""

    def __init__(self, field: str) -> None:
        super().__init__(f"{field} contains an invalid character")
        self.field = field


class DateOutOfRangeError(DomainException):
    """Raised when a date falls outside the supported range once converted to UTC."""

    def __init__(self, field: str) -> None:
        super().__init__(f"{field} is outside the supported date range in UTC")
        self.field = field


class InvalidImportJobStateError(DomainException):
    """Raised when an invalid state transition or operation is performed on an ImportJob."""


class InconsistentCountersError(DomainException):
    """Raised when ImportJob row counters are negative or inconsistent."""


class ImportJobNotFoundError(DomainException):
    """Raised when an operation attempts to update a non-existent ImportJob."""


class InvalidMonthError(DomainException):
    """Raised when a text is not a calendar month. The message never quotes the text."""

    def __init__(self) -> None:
        super().__init__("month must be written as YYYY-MM, from 0001-01 to 9999-12")
