"""Contract of the model that checks the meaning of an answer."""

from collections.abc import Sequence
from typing import Protocol

from mesaiq.application.dtos.answers import Claim
from mesaiq.application.dtos.support import CheckedSupport


class SupportProvider(Protocol):
    """Port for the check of the statements against the sources that each one cites."""

    async def check_support(self, claims: Sequence[Claim]) -> CheckedSupport:
        """Judge all the statements in one call, numbered from 1 in the order received.

        Statements and reviews are untrusted text. Implementations must keep them apart from
        the instructions, and offer no tool. The verdicts returned may be incomplete.

        Raises:
            LLMTimeoutError: the provider took too long.
            LLMInvalidResponseError: the verdicts did not follow the expected format.
            LLMProviderError: any other failure (quota, network, server).
        """
        ...
