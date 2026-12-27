"""Validation rules shared by domain entities."""

from mesaiq.domain.exceptions import InvalidCharacterError


def ensure_storable_text(field: str, value: str) -> None:
    """Reject characters that cannot be stored as UTF-8 text in the database.

    These are the null character and lone surrogates.
    """
    if any(char == "\x00" or "\ud800" <= char <= "\udfff" for char in value):
        raise InvalidCharacterError(field)
