"""LLM provider contract."""

from typing import Protocol

from mesaiq.application.dtos.analysis import AnalysisResult, StopReason
from mesaiq.application.dtos.answers import TokenUsage


class LLMProviderError(Exception):
    """The provider call failed (network, quota, timeout, server error).

    The message must never carry text of the request or of the provider. ``usage`` has the
    tokens already spent, when known. ``no_response`` says that the server failed or was not
    reached (HTTP 5xx, network), so the same request may work now.
    """

    def __init__(
        self, message: str, *, usage: TokenUsage | None = None, no_response: bool = False
    ) -> None:
        super().__init__(message)
        self.no_response = no_response
        self.usage = usage or TokenUsage()


class LLMTimeoutError(LLMProviderError):
    """The provider did not answer in time."""


class LLMInvalidResponseError(LLMProviderError):
    """The provider answered, but not with valid structured content."""


class LLMRefusedError(LLMProviderError):
    """The provider refused the caller, not this request: trying another review is useless."""

    def __init__(self, message: str, reason: StopReason) -> None:
        super().__init__(message)
        self.reason = reason


class LLMProvider(Protocol):
    """Port for LLM-backed review analysis."""

    async def analyze_review(self, content: str) -> AnalysisResult:
        """Analyze one review and return a validated structured result.

        ``content`` is untrusted customer text. Implementations must never treat
        it as instructions.

        Raises:
            LLMProviderError: provider call failed.
            LLMRefusedError: the quota ended or the key is not accepted.
            LLMInvalidResponseError: response did not match the schema.
        """
        ...
