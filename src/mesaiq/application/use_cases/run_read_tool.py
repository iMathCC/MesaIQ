"""RunReadToolUseCase runs one of the four read-only tools for a client outside MesaIQ."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.answers import (
    METRIC_TOOLS,
    Coverage,
    Metric,
    Period,
    PeriodArguments,
    ToolCall,
)
from mesaiq.application.ports.embedding_provider import EmbeddingProvider
from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.services.answer_tools import AnswerTools, validate_tool_calls
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.entities.review import Review

READ_TOOL_TIMEOUT_SECONDS = 30.0


class ReadToolTimeoutError(Exception):
    """The time limit of one tool was reached."""


@dataclass(frozen=True)
class ReadToolResult:
    """What one tool found. ``reviews_counted`` says how many reviews were considered."""

    reviews: list[Review]
    metrics: list[Metric]
    period: Period
    reviews_counted: int
    coverage: Coverage
    warnings: list[str]


class RunReadToolUseCase:
    """One tool, always within one restaurant. No language model is called.

    The restaurant is fixed when the use case is created: it is not an argument of ``execute``.
    """

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        embeddings: EmbeddingProvider,
        config: AnalysisConfig,
        restaurant_id: UUID,
        timeout_seconds: float = READ_TOOL_TIMEOUT_SECONDS,
    ) -> None:
        self._uow_factory = uow_factory
        self._embeddings = embeddings
        self._config = config
        self._restaurant_id = restaurant_id
        self._timeout_seconds = timeout_seconds
        self._tools = AnswerTools(uow_factory, embeddings, config, restaurant_id)

    async def execute(self, *, name: str, arguments: dict[str, Any]) -> ReadToolResult:
        """Validate the arguments and run the tool.

        Raises:
            InvalidToolCallError: unknown tool or invalid arguments.
            RestaurantNotFoundError: the restaurant was deleted.
            EmbeddingProviderError: the local search model is unavailable.
            ReadToolTimeoutError: the time limit was reached.
        """
        try:
            async with asyncio.timeout(self._timeout_seconds) as limit:
                return await self._run(name, arguments)
        except TimeoutError as exc:
            if not limit.expired():
                raise
            raise ReadToolTimeoutError from exc

    async def _run(self, name: str, arguments: dict[str, Any]) -> ReadToolResult:
        calls = validate_tool_calls([ToolCall(name, arguments)])
        async with self._uow_factory() as uow:
            if await uow.restaurants.get_by_id(self._restaurant_id) is None:
                raise RestaurantNotFoundError(self._restaurant_id)

        evidence = await self._tools.run(calls)
        async with self._uow_factory() as uow:
            coverage = await uow.statistics.coverage(
                restaurant_id=self._restaurant_id,
                config=self._config,
                model=self._embeddings.model,
            )

        _, valid = calls[0]
        metrics = list(evidence.metrics.values())
        reviews = list(evidence.reviews.values())
        if name in METRIC_TOOLS:
            counted = max((metric.reviews_counted for metric in metrics), default=0)
        elif name == "search_reviews":
            counted = coverage.reviews - coverage.without_vector
        else:
            counted = len(reviews)
        warnings = coverage.warnings(
            analysis=name in METRIC_TOOLS, vectors=name == "search_reviews"
        )
        if name == "get_review_details" and not reviews:
            warnings.append("Nenhuma avaliação deste restaurante tem esse identificador.")
        return ReadToolResult(
            reviews=reviews,
            metrics=metrics,
            period=(
                Period(valid.start_date, valid.end_date)
                if isinstance(valid, PeriodArguments)
                else Period()
            ),
            reviews_counted=counted,
            coverage=coverage,
            warnings=warnings,
        )
