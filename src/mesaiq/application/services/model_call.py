"""The only rule for calling the model again while answering a question."""

import asyncio
from collections.abc import Awaitable, Callable

from mesaiq.application.ports.llm_provider import LLMProviderError

RETRY_PAUSE_SECONDS = 1.0
MIN_CALL_SECONDS = 2.0  # the fastest checks measured in evals/support took almost this long


async def call_with_one_retry[T](
    call: Callable[[], Awaitable[T]],
    *,
    deadline: float,
    on_retry: Callable[[LLMProviderError], None],
) -> T:
    """Call the model, and once more if it did not respond and there is still time.

    A refusal (quota, key) or a response, even an invalid one, is never asked for again.
    ``deadline`` is a time of the event loop. The caller must also enforce it.
    """
    try:
        return await call()
    except LLMProviderError as exc:
        left = deadline - asyncio.get_running_loop().time()
        if not exc.no_response or left < RETRY_PAUSE_SECONDS + MIN_CALL_SECONDS:
            raise
        on_retry(exc)
    await asyncio.sleep(RETRY_PAUSE_SECONDS)
    return await call()
