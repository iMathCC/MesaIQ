"""The four read-only tools that a model may ask for, in the API or through MCP."""

from collections.abc import Callable
from uuid import UUID

from pydantic import ValidationError

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.answers import (
    MAX_TOOL_CALLS,
    TOOLS,
    Evidence,
    Metric,
    MetricUnit,
    Period,
    ReviewDetailsArguments,
    ReviewMetricsArguments,
    SearchReviewsArguments,
    ToolArguments,
    ToolCall,
    TopIssuesArguments,
)
from mesaiq.application.ports.embedding_provider import EmbeddingProvider
from mesaiq.application.ports.llm_provider import LLMInvalidResponseError
from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.use_cases.search_reviews import SearchReviewsUseCase
from mesaiq.domain.enums import AspectCategory, Sentiment
from mesaiq.domain.exceptions import DomainException
from mesaiq.domain.validation import ensure_storable_text

_SENTIMENTS = {
    Sentiment.POSITIVE: "positivo",
    Sentiment.NEUTRAL: "neutro",
    Sentiment.NEGATIVE: "negativo",
}
_CATEGORIES = {
    AspectCategory.FOOD_QUALITY: "qualidade da comida",
    AspectCategory.DELIVERY: "entrega",
    AspectCategory.PACKAGING: "embalagem",
    AspectCategory.CUSTOMER_SERVICE: "atendimento",
    AspectCategory.PRICE_VALUE: "preço",
    AspectCategory.OTHER: "outros assuntos",
}


class InvalidToolCallError(LLMInvalidResponseError):
    """The model asked for something that is not allowed. ``code`` never has its text."""

    def __init__(self, code: str) -> None:
        super().__init__(f"The tool request was refused ({code})")
        self.code = code


def validate_tool_calls(calls: list[ToolCall]) -> list[tuple[str, ToolArguments]]:
    """Check every call before running any of them.

    Raises:
        InvalidToolCallError: one call is wrong, which refuses all of them.
    """
    if not calls:
        raise InvalidToolCallError("no_tool")
    if len(calls) > MAX_TOOL_CALLS:
        raise InvalidToolCallError("too_many_tools")
    valid = []
    for call in calls:
        schema = TOOLS.get(call.name)
        if schema is None:
            raise InvalidToolCallError("unknown_tool")
        if "restaurant_id" in call.arguments:
            raise InvalidToolCallError("restaurant_id_from_model")
        try:
            arguments = schema.model_validate(call.arguments)
            for name, value in arguments.model_dump().items():
                if isinstance(value, str):
                    ensure_storable_text(name, value)
        except (ValidationError, DomainException) as exc:
            # The cause quotes the arguments: only ``code`` may be logged.
            raise InvalidToolCallError("invalid_arguments") from exc
        valid.append((call.name, arguments))
    return valid


class AnswerTools:
    """Run validated tools within one restaurant, which the model cannot choose."""

    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        embeddings: EmbeddingProvider,
        config: AnalysisConfig,
        restaurant_id: UUID,
    ) -> None:
        self._uow_factory = uow_factory
        self._search = SearchReviewsUseCase(uow_factory, embeddings)
        self._config = config
        self._restaurant_id = restaurant_id

    async def run(self, calls: list[tuple[str, ToolArguments]]) -> Evidence:
        """Run the tools in order. Metrics of different calls get different identifiers."""
        evidence = Evidence()
        for index, (_, arguments) in enumerate(calls, start=1):
            prefix = f"q{index}"
            match arguments:
                case ReviewMetricsArguments():
                    await self._review_metrics(arguments, prefix, evidence)
                case TopIssuesArguments():
                    await self._top_issues(arguments, prefix, evidence)
                case SearchReviewsArguments():
                    await self._search_reviews(arguments, evidence)
                case ReviewDetailsArguments():
                    await self._review_details(arguments, evidence)
        return evidence

    async def _review_metrics(
        self, arguments: ReviewMetricsArguments, prefix: str, evidence: Evidence
    ) -> None:
        period = Period(arguments.start_date, arguments.end_date)
        async with self._uow_factory() as uow:
            found = await uow.statistics.review_statistics(
                restaurant_id=self._restaurant_id, config=self._config, period=period
            )

        def add(
            name: str,
            label: str,
            value: float,
            unit: MetricUnit = MetricUnit.COUNT,
            counted: int = found.reviews,
            rating: int | None = None,
        ) -> None:
            key = f"{prefix}.{name}"
            evidence.metrics[key] = Metric(key, label, value, unit, counted, period, rating)

        add("reviews", "Total de avaliações", found.reviews)
        if found.average_rating is not None:
            add("average_rating", "Nota média", found.average_rating, MetricUnit.AVERAGE)
        for rating, count in found.ratings.items():
            add(f"rating_{rating}", f"Avaliações com nota {rating}", count, rating=rating)
        add("analyzed", "Avaliações com análise de sentimento", found.analyzed)
        if found.analyzed:  # a zero without any analysis would look like a real result
            for sentiment, name in _SENTIMENTS.items():
                add(
                    f"{sentiment}_reviews",
                    f"Avaliações com sentimento {name}",
                    found.sentiments[sentiment],
                    counted=found.analyzed,
                )
                add(
                    f"{sentiment}_percentage",
                    f"Porcentagem das analisadas com sentimento {name}",
                    found.sentiment_percentages[sentiment],
                    MetricUnit.PERCENT,
                    found.analyzed,
                )

    async def _top_issues(
        self, arguments: TopIssuesArguments, prefix: str, evidence: Evidence
    ) -> None:
        period = Period(arguments.start_date, arguments.end_date)
        async with self._uow_factory() as uow:
            found = await uow.statistics.top_issues(
                restaurant_id=self._restaurant_id,
                config=self._config,
                period=period,
                limit=arguments.limit,
            )
        if not found.analyzed:
            return

        def add(name: str, label: str, value: float, unit: MetricUnit = MetricUnit.COUNT) -> None:
            key = f"{prefix}.{name}"
            evidence.metrics[key] = Metric(key, label, value, unit, found.analyzed, period)

        add("analyzed", "Avaliações com análise de aspectos", found.analyzed)
        add("criticized_aspects", "Aspectos com alguma crítica nesta lista", len(found.issues))
        for issue in found.issues:
            name = _CATEGORIES[issue.category]
            add(f"{issue.category}_reviews", f"Avaliações com crítica: {name}", issue.reviews)
            add(
                f"{issue.category}_percentage",
                f"Porcentagem das analisadas com crítica: {name}",
                issue.percentage,
                MetricUnit.PERCENT,
            )

    async def _search_reviews(self, arguments: SearchReviewsArguments, evidence: Evidence) -> None:
        found = await self._search.execute(
            restaurant_id=self._restaurant_id, question=arguments.query, limit=arguments.limit
        )
        evidence.reviews.update({hit.review.id: hit.review for hit in found.hits})

    async def _review_details(self, arguments: ReviewDetailsArguments, evidence: Evidence) -> None:
        async with self._uow_factory() as uow:
            if arguments.review_id:
                review = await uow.reviews.find(
                    restaurant_id=self._restaurant_id, review_id=arguments.review_id
                )
            else:
                review = await uow.reviews.find_by_external_id(
                    restaurant_id=self._restaurant_id,
                    source_system=arguments.source_system or "",
                    external_id=arguments.external_id or "",
                )
        if review is not None:
            evidence.reviews[review.id] = review
