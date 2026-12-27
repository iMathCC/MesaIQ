"""Unit tests for the evidence verification service."""

import unicodedata

import pytest

from mesaiq.application.dtos.analysis import AnalysisResult, AspectResult
from mesaiq.application.ports.llm_provider import LLMInvalidResponseError
from mesaiq.application.services.evidence_verifier import verify_evidence
from mesaiq.domain.enums import AspectCategory, Sentiment

REVIEW = "A Picanha estava ótima,\n  mas o garçom   foi grosseiro. Pão frio!"


def _result(*evidence: str) -> AnalysisResult:
    return AnalysisResult(
        overall_sentiment=Sentiment.NEUTRAL,
        summary="ok",
        aspects=[
            AspectResult(category=AspectCategory.OTHER, sentiment=Sentiment.NEUTRAL, evidence=text)
            for text in evidence
        ],
    )


@pytest.mark.parametrize(
    "evidence",
    [
        "A Picanha estava ótima",
        REVIEW,
        "a picanha ESTAVA ÓTIMA",
        "ótima, mas o garçom foi grosseiro",
        "  garçom\tfoi\u00a0grosseiro\n",
        unicodedata.normalize("NFD", "garçom foi"),
        unicodedata.normalize("NFD", "PÃO FRIO"),
    ],
)
def test_excerpts_of_the_review_are_accepted(evidence: str) -> None:
    verify_evidence(_result(evidence), REVIEW)


def test_decomposed_review_matches_composed_evidence() -> None:
    verify_evidence(_result("garçom", "Pão"), unicodedata.normalize("NFD", REVIEW))


def test_analysis_without_aspects_is_accepted() -> None:
    verify_evidence(_result(), REVIEW)


@pytest.mark.parametrize(
    "evidence",
    [
        "sobremesa",
        "picanha estava otima",  # accents matter
        "garcom",
        "picanha ótima",  # skips a word
        "picanha estava ótimo",  # one letter away
        "ótima mas o garçom",  # punctuation matters
        "garçomfoi",  # spaces may vary in number, not disappear
        "a picanha ... grosseiro",
        " \t\n\u00a0",
    ],
)
def test_anything_else_is_rejected(evidence: str) -> None:
    with pytest.raises(LLMInvalidResponseError):
        verify_evidence(_result(evidence), REVIEW)


def test_compatibility_forms_are_different_text() -> None:
    """NFC only: NFKC would also turn the "½" sign into the three characters "1⁄2"."""  # noqa: RUF002
    with pytest.raises(LLMInvalidResponseError):
        verify_evidence(_result("1\u20442 porção"), "½ porção")


def test_error_counts_the_failures_without_showing_them() -> None:
    with pytest.raises(LLMInvalidResponseError) as info:
        verify_evidence(_result("Picanha", "segredo inventado", "Pão frio", "   "), REVIEW)
    assert str(info.value) == "2 of 4 evidence excerpts not found in the review"
