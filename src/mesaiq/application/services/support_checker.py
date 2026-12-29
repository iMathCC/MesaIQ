"""Check the meaning of verified statements in a separate call to a model, by default the same one."""

from collections.abc import Sequence

from mesaiq.application.dtos.answers import Claim
from mesaiq.application.dtos.support import CheckedSupport
from mesaiq.application.ports.llm_provider import LLMInvalidResponseError
from mesaiq.application.ports.support_provider import SupportProvider


class SupportCheckerService:
    """Get exactly one verdict for each statement, or fail.

    It is an opinion of a model, which can be wrong in both ways. It is not a proof.
    """

    def __init__(self, provider: SupportProvider) -> None:
        self._provider = provider

    async def check(self, claims: Sequence[Claim]) -> CheckedSupport:
        """Return the verdicts in the order of ``claims``.

        Raises:
            LLMProviderError: the call failed, or a verdict is missing, extra or repeated.
        """
        checked = await self._provider.check_support(claims)
        verdicts = sorted(checked.verdicts, key=lambda verdict: verdict.claim)
        if [verdict.claim for verdict in verdicts] != list(range(1, len(claims) + 1)):
            raise LLMInvalidResponseError(
                "The check did not return one verdict per claim", usage=checked.usage
            )
        return CheckedSupport(verdicts, checked.usage)
