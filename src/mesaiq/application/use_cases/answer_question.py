"""AnswerQuestionUseCase answers one question about a restaurant, with verified sources."""

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.answers import (
    TOOLS,
    Answer,
    AnswerStatus,
    Claim,
    TokenUsage,
)
from mesaiq.application.ports.answer_provider import AnswerProvider
from mesaiq.application.ports.embedding_provider import EmbeddingProvider
from mesaiq.application.ports.llm_provider import LLMProviderError, LLMTimeoutError
from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.services.answer_tools import AnswerTools, validate_tool_calls
from mesaiq.application.services.citation_verifier import CitationVerifierService
from mesaiq.application.services.question import clean_question
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError

logger = logging.getLogger(__name__)

ANSWER_TIMEOUT_SECONDS = 30.0
_METRIC_TOOLS = {"get_review_metrics", "get_top_issues"}


class _Trace:
    """What may be logged about one question: names, counts and codes, never text."""

    def __init__(self) -> None:
        self.tools: list[str] = []
        self.usage = TokenUsage()
        self._start = time.monotonic()

    def log(self, status: str, error: str = "-") -> None:
        logger.info(
            "Answer finished: status=%s error=%s tools=%s duration_ms=%d "
            "input_tokens=%d output_tokens=%d",
            status,
            error,
            ",".join(self.tools) or "-",
            (time.monotonic() - self._start) * 1000,
            self.usage.input_tokens,
            self.usage.output_tokens,
        )


class AnswerQuestionUseCase:
    """One question, one round of tools and no history.

    1. The model chooses up to three read-only tools, without seeing any data.
    2. The server validates and runs them, always within the restaurant of the route.
    3. The model writes the answer from the results, with no tool available.
    4. The server verifies every source and number, and refuses the whole answer otherwise.

    No transaction is open during the calls to the model, and nothing is retried.
    """

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        provider: AnswerProvider,
        embeddings: EmbeddingProvider,
        config: AnalysisConfig,
        timeout_seconds: float = ANSWER_TIMEOUT_SECONDS,
    ) -> None:
        self._uow_factory = uow_factory
        self._provider = provider
        self._embeddings = embeddings
        self._config = config
        self._timeout_seconds = timeout_seconds
        self._verifier = CitationVerifierService()

    async def execute(self, *, restaurant_id: UUID, question: str) -> Answer:
        """Return a verified answer, or that there is no data.

        Raises:
            DomainException: the question is blank, too long or has invalid characters.
            RestaurantNotFoundError: the restaurant does not exist.
            LLMTimeoutError: the time limit for the whole answer was reached.
            LLMInvalidResponseError: the model broke a rule. Nothing of it is returned.
            LLMProviderError: the model is unavailable or out of quota.
            EmbeddingProviderError: the local search model is unavailable.
        """
        question = clean_question(question)
        trace = _Trace()
        try:
            async with asyncio.timeout(self._timeout_seconds) as limit:
                answer = await self._answer(restaurant_id, question, trace)
        except LLMProviderError as exc:
            trace.usage += exc.usage
            # Codes and provider messages are controlled by the application.
            trace.log("failed", getattr(exc, "code", None) or str(exc))
            raise
        except TimeoutError as exc:
            if not limit.expired():
                trace.log("failed", type(exc).__name__)
                raise
            trace.log("failed", "timeout")
            raise LLMTimeoutError("The answer took too long") from exc
        except Exception as exc:
            trace.log("failed", type(exc).__name__)
            raise
        trace.log(answer.status)
        return answer

    async def _answer(self, restaurant_id: UUID, question: str, trace: _Trace) -> Answer:
        async with self._uow_factory() as uow:
            if await uow.restaurants.get_by_id(restaurant_id) is None:
                raise RestaurantNotFoundError(restaurant_id)

        selection = await self._provider.choose_tools(question, datetime.now(UTC).date())
        trace.usage += selection.usage
        # A name invented by the model is free text, so it is not logged.
        trace.tools = [call.name if call.name in TOOLS else "unknown" for call in selection.calls]
        calls = validate_tool_calls(selection.calls)
        tools = AnswerTools(self._uow_factory, self._embeddings, self._config, restaurant_id)
        evidence = await tools.run(calls)
        async with self._uow_factory() as uow:
            coverage = await uow.statistics.coverage(
                restaurant_id=restaurant_id, config=self._config, model=self._embeddings.model
            )

        claims: list[Claim] = []
        if not evidence.is_empty:
            drafted = await self._provider.write_answer(question, evidence)
            trace.usage += drafted.usage
            claims = self._verifier.verify(drafted.draft, evidence, restaurant_id)
        return Answer(
            status=AnswerStatus.ANSWERED if claims else AnswerStatus.NO_DATA,
            claims=claims,
            coverage=coverage,
            missing_analysis=coverage.without_analysis > 0
            and not _METRIC_TOOLS.isdisjoint(trace.tools),
            missing_vectors=coverage.without_vector > 0 and "search_reviews" in trace.tools,
            tools=trace.tools,
            usage=trace.usage,
        )
