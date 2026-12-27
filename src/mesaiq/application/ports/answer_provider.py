"""Contract of the model that answers questions."""

from datetime import date
from typing import Protocol

from mesaiq.application.dtos.answers import DraftedAnswer, Evidence, ToolSelection


class AnswerProvider(Protocol):
    """Port for the two calls of an answer. Neither has access to data or runs a tool.

    The question and the reviews are untrusted text. Implementations must keep them apart
    from the instructions.

    Both methods raise:
        LLMTimeoutError: the provider took too long.
        LLMInvalidResponseError: the answer did not follow the expected format.
        LLMProviderError: any other failure (quota, network, server).
    """

    async def choose_tools(self, question: str, today: date) -> ToolSelection:
        """Ask which tools to run. The calls returned have not been validated."""
        ...

    async def write_answer(self, question: str, evidence: Evidence) -> DraftedAnswer:
        """Write the answer from the evidence only, with no tool available."""
        ...
