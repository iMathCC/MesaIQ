"""Check that the text produced by an LLM can be stored."""

from mesaiq.application.dtos.analysis import AnalysisResult
from mesaiq.application.ports.llm_provider import LLMInvalidResponseError
from mesaiq.domain.exceptions import InvalidCharacterError
from mesaiq.domain.validation import ensure_storable_text


def verify_storable_text(result: AnalysisResult) -> None:
    """Require the summary and every evidence to be storable.

    Raises:
        LLMInvalidResponseError: names the field, never its content.
    """
    try:
        ensure_storable_text("summary", result.summary)
        for aspect in result.aspects:
            ensure_storable_text("evidence", aspect.evidence)
    except InvalidCharacterError as exc:
        raise LLMInvalidResponseError(str(exc)) from exc
