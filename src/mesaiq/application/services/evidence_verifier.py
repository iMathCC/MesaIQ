"""Check that the evidence of an analysis was really taken from the review."""

import unicodedata

from mesaiq.application.dtos.analysis import AnalysisResult
from mesaiq.application.ports.llm_provider import LLMInvalidResponseError


def _normalize(text: str) -> str:
    """Remove differences of letter case, whitespace and Unicode composition only."""
    folded = unicodedata.normalize("NFC", text).casefold()
    return " ".join(unicodedata.normalize("NFC", folded).split())


def verify_evidence(result: AnalysisResult, review_content: str) -> None:
    """Require every evidence excerpt to exist in the review text.

    This proves that the excerpt exists, not that it supports the classification.

    Raises:
        LLMInvalidResponseError: at least one excerpt is blank or not in the review.
            The message has only counts, because it is stored and shown by the API.
    """
    content = _normalize(review_content)
    excerpts = [_normalize(aspect.evidence) for aspect in result.aspects]
    missing = sum(not excerpt or excerpt not in content for excerpt in excerpts)
    if missing:
        raise LLMInvalidResponseError(
            f"{missing} of {len(excerpts)} evidence excerpts not found in the review"
        )
