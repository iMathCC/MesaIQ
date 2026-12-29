"""AnswerQuestionUseCase answers one question about a restaurant, with verified sources."""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.answers import (
    METRIC_TOOLS,
    TOOLS,
    Answer,
    AnswerStatus,
    Claim,
    TokenUsage,
)
from mesaiq.application.dtos.support import CheckedSupport, count_deviations
from mesaiq.application.ports.answer_provider import AnswerProvider
from mesaiq.application.ports.embedding_provider import EmbeddingProvider
from mesaiq.application.ports.llm_provider import LLMProviderError, LLMTimeoutError
from mesaiq.application.ports.support_provider import SupportProvider
from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.services.answer_tools import AnswerTools, validate_tool_calls
from mesaiq.application.services.citation_verifier import (
    CitationVerifierService,
    UngroundedAnswerError,
)
from mesaiq.application.services.model_call import call_with_one_retry
from mesaiq.application.services.question import clean_question
from mesaiq.application.services.support_checker import SupportCheckerService
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError

logger = logging.getLogger(__name__)

ANSWER_TIMEOUT_SECONDS = 30.0


class _Trace:
    """What may be logged about one question: names, counts and codes, never text."""

    def __init__(self) -> None:
        self.tools: list[str] = []
        self.usage = TokenUsage()
        self.retries = 0
        self._start = time.monotonic()

    def retried(self, failure: LLMProviderError) -> None:
        self.usage += failure.usage
        self.retries += 1

    def log(self, status: str, error: str = "-") -> None:
        logger.info(
            "Answer finished: status=%s error=%s tools=%s retries=%d duration_ms=%d "
            "input_tokens=%d output_tokens=%d",
            status,
            error,
            ",".join(self.tools) or "-",
            self.retries,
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
    5. Unless the check is off, a model says whether the sources of each statement support its
       meaning. What they do not support is removed. If the check fails, the answer is shown
       with a warning that it was not checked.

    No transaction is open during the calls to the model. Each call is tried again, once,
    only when the model did not respond.
    """

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        provider: AnswerProvider,
        embeddings: EmbeddingProvider,
        config: AnalysisConfig,
        timeout_seconds: float = ANSWER_TIMEOUT_SECONDS,
        support: SupportProvider | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._provider = provider
        self._embeddings = embeddings
        self._config = config
        self._timeout_seconds = timeout_seconds
        self._verifier = CitationVerifierService()
        self._checker = SupportCheckerService(support) if support else None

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
        deadline = asyncio.get_running_loop().time() + self._timeout_seconds
        try:
            async with asyncio.timeout_at(deadline) as limit:
                answer = await self._answer(restaurant_id, question, deadline, trace)
            # Outside the block above: at the time limit, the verified answer is not lost.
            if self._checker and answer.claims:
                answer = await self._check_support(self._checker, answer, deadline, trace)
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

    async def _answer(
        self, restaurant_id: UUID, question: str, deadline: float, trace: _Trace
    ) -> Answer:
        async with self._uow_factory() as uow:
            if await uow.restaurants.get_by_id(restaurant_id) is None:
                raise RestaurantNotFoundError(restaurant_id)

        selection = await call_with_one_retry(
            lambda: self._provider.choose_tools(question, datetime.now(UTC).date()),
            deadline=deadline,
            on_retry=trace.retried,
        )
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
            drafted = await call_with_one_retry(
                lambda: self._provider.write_answer(question, evidence),
                deadline=deadline,
                on_retry=trace.retried,
            )
            trace.usage += drafted.usage
            claims = self._verifier.verify(drafted.draft, evidence, restaurant_id)
        return Answer(
            status=AnswerStatus.ANSWERED if claims else AnswerStatus.NO_DATA,
            claims=claims,
            coverage=coverage,
            missing_analysis=coverage.without_analysis > 0
            and not METRIC_TOOLS.isdisjoint(trace.tools),
            missing_vectors=coverage.without_vector > 0 and "search_reviews" in trace.tools,
            tools=trace.tools,
            usage=trace.usage,
        )

    async def _check_support(
        self, checker: SupportCheckerService, answer: Answer, deadline: float, trace: _Trace
    ) -> Answer:
        """Remove what the sources do not support, or say that the check did not happen."""
        start = time.monotonic()
        retries_before = trace.retries
        try:
            async with asyncio.timeout_at(deadline):
                checked = await call_with_one_retry(
                    lambda: checker.check(answer.claims), deadline=deadline, on_retry=trace.retried
                )
        except Exception as exc:
            usage = exc.usage if isinstance(exc, LLMProviderError) else TokenUsage()
            trace.usage += usage
            # Messages of LLMProviderError are controlled by the application.
            error = str(exc) if isinstance(exc, LLMProviderError) else type(exc).__name__
            attempts = 1 + trace.retries - retries_before
            _log_check(answer, None, usage, start, attempts, error)
            return replace(answer, support_check_failed=True, usage=trace.usage)

        trace.usage += checked.usage
        attempts = 1 + trace.retries - retries_before
        _log_check(answer, checked, checked.usage, start, attempts)
        claims = [
            claim
            for claim, verdict in zip(answer.claims, checked.verdicts, strict=True)
            if verdict.supported
        ]
        if not claims:
            raise UngroundedAnswerError("no_supported_claim")
        return replace(
            answer,
            claims=claims,
            unsupported_claims=len(answer.claims) - len(claims),
            usage=trace.usage,
        )


def _log_check(
    answer: Answer,
    checked: CheckedSupport | None,
    usage: TokenUsage,
    start: float,
    attempts: int,
    error: str = "-",
) -> None:
    """Counts, kinds of deviation and cost: never text of a statement or of a review."""
    deviations = count_deviations(checked.verdicts) if checked else {}
    logger.info(
        "Support check finished: status=%s error=%s attempts=%d claims=%d unsupported=%d "
        "deviations=%s duration_ms=%d input_tokens=%d output_tokens=%d",
        "checked" if checked else "failed",
        error,
        attempts,
        len(answer.claims),
        sum(deviations.values()),
        ",".join(f"{kind}:{count}" for kind, count in deviations.items()) or "-",
        (time.monotonic() - start) * 1000,
        usage.input_tokens,
        usage.output_tokens,
    )
