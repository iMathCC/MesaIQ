"""LLM provider contract."""

from typing import Protocol

from mesaiq.application.dtos.analysis import AnalysisResult
from mesaiq.application.dtos.answers import TokenUsage


class LLMProviderError(Exception):
    """The provider call failed (network, quota, timeout, server error).

    The message must never carry text of the request or of the provider. ``usage`` has the
    tokens already spent, when known.
    """

    def __init__(self, message: str, *, usage: TokenUsage | None = None) -> None:
        super().__init__(message)
        self.usage = usage or TokenUsage()


class LLMTimeoutError(LLMProviderError):
    """The provider did not answer in time."""


class LLMInvalidResponseError(LLMProviderError):
    """The provider answered, but not with valid structured content."""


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
