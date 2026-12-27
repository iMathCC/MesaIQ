"""Validation of a question written by a user."""

from mesaiq.domain.exceptions import EmptyFieldError, FieldTooLongError
from mesaiq.domain.validation import ensure_storable_text

MAX_QUESTION_LENGTH = 500


def clean_question(question: str) -> str:
    """Return the question without surrounding spaces.

    Raises:
        DomainException: the question is blank, too long or has invalid characters.
    """
    question = question.strip()
    if not question:
        raise EmptyFieldError("question cannot be empty")
    if len(question) > MAX_QUESTION_LENGTH:
        raise FieldTooLongError("question", MAX_QUESTION_LENGTH, len(question))
    ensure_storable_text("question", question)
    return question
