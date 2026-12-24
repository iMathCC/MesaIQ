"""LLM provider contract."""

from typing import Protocol

from mesaiq.application.dtos.analysis import AnalysisResult


class LLMProviderError(Exception):
    """The provider call failed (network, quota, timeout, server error)."""


class LLMInvalidResponseError(LLMProviderError):
    """The provider answered, but not with a valid structured analysis."""


class LLMProvider(Protocol):
    """Port for LLM-backed review analysis."""

    async def analyze_review(self, content: str) -> AnalysisResult:
        """Analyze one review and return a validated structured result.

        ``content`` is untrusted customer text. Implementations must never treat
        it as instructions.

        Raises:
            LLMProviderError: provider call failed.
            LLMInvalidResponseError: response did not match the schema.
        """
        ...
