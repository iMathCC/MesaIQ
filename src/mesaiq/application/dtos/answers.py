"""Typed DTOs for answering a question with verified sources."""

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from mesaiq.domain.entities.review import MAX_EXTERNAL_ID_LENGTH, MAX_SOURCE_SYSTEM_LENGTH, Review
from mesaiq.domain.enums import AspectCategory

MAX_TOOL_CALLS = 3
MAX_CLAIMS = 8
MAX_CLAIM_LENGTH = 500
MAX_SOURCES_PER_CLAIM = 10
MAX_ANSWER_SEARCH_LIMIT = 10

_Day = Annotated[date, Field(ge=date(2000, 1, 1), le=date(2100, 12, 31))]


class ToolArguments(BaseModel):
    """Arguments chosen by the model.

    Unknown fields are refused. That includes ``restaurant_id``, which is never an argument:
    the application takes it from the route.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)


class PeriodArguments(ToolArguments):
    """An optional period of publication, with both days included."""

    start_date: _Day | None = Field(default=None, description="Primeiro dia, AAAA-MM-DD")
    end_date: _Day | None = Field(default=None, description="Último dia, AAAA-MM-DD")

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must not be after end_date")
        return self


class ReviewMetricsArguments(PeriodArguments):
    """Contagens, nota média e distribuição das avaliações por nota e por sentimento."""


class TopIssuesArguments(PeriodArguments):
    """Aspectos mais criticados, com a quantidade de avaliações que criticam cada um."""

    limit: int = Field(default=len(AspectCategory), ge=1, le=len(AspectCategory))


class SearchReviewsArguments(ToolArguments):
    """Busca por significado. Devolve o texto das avaliações mais próximas da consulta."""

    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    limit: int = Field(default=5, ge=1, le=MAX_ANSWER_SEARCH_LIMIT)


class ReviewDetailsArguments(ToolArguments):
    """Uma avaliação específica: por review_id, ou por source_system e external_id juntos."""

    review_id: UUID | None = None
    source_system: str | None = Field(
        default=None, min_length=1, max_length=MAX_SOURCE_SYSTEM_LENGTH
    )
    external_id: str | None = Field(default=None, min_length=1, max_length=MAX_EXTERNAL_ID_LENGTH)

    @model_validator(mode="after")
    def _one_identifier(self) -> Self:
        pair = (self.source_system is not None, self.external_id is not None)
        if pair != ((False, False) if self.review_id else (True, True)):
            raise ValueError("use review_id alone, or source_system with external_id")
        return self


# The only tools the model may ask for. All of them only read.
TOOLS: dict[str, type[ToolArguments]] = {
    "get_review_metrics": ReviewMetricsArguments,
    "get_top_issues": TopIssuesArguments,
    "search_reviews": SearchReviewsArguments,
    "get_review_details": ReviewDetailsArguments,
}
METRIC_TOOLS = frozenset({"get_review_metrics", "get_top_issues"})


@dataclass(frozen=True)
class ToolCall:
    """A tool requested by the model. Nothing in it has been validated yet."""

    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class TokenUsage:
    """Tokens charged by the provider."""

    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: "TokenUsage") -> "TokenUsage":
        return TokenUsage(
            self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens
        )


@dataclass(frozen=True)
class ToolSelection:
    """First call: which tools to run."""

    calls: list[ToolCall]
    usage: TokenUsage


class AnswerStatus(StrEnum):
    """Whether the retrieved data answers the question."""

    ANSWERED = "answered"
    NO_DATA = "no_data"


class DraftClaim(BaseModel):
    """One statement written by the model, with the sources that support it."""

    model_config = ConfigDict(extra="forbid")

    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CLAIM_LENGTH)
    ]
    review_ids: list[UUID] = Field(default_factory=list, max_length=MAX_SOURCES_PER_CLAIM)
    metric_ids: list[str] = Field(default_factory=list, max_length=MAX_SOURCES_PER_CLAIM)


class DraftAnswer(BaseModel):
    """Structured output of the second call. It is not shown before being verified."""

    model_config = ConfigDict(extra="forbid")

    status: AnswerStatus
    claims: list[DraftClaim] = Field(default_factory=list, max_length=MAX_CLAIMS)


@dataclass(frozen=True)
class DraftedAnswer:
    """Second call: the draft and its cost."""

    draft: DraftAnswer
    usage: TokenUsage


@dataclass(frozen=True)
class Period:
    """Publication dates considered, both included. None means no limit."""

    start: date | None = None
    end: date | None = None

    def __str__(self) -> str:
        """In Brazilian Portuguese, to be read next to a metric."""
        start, end = (day and day.strftime("%d/%m/%Y") for day in (self.start, self.end))
        if start and end:
            return f"de {start} a {end}"
        if start:
            return f"a partir de {start}"
        return f"até {end}" if end else "todas as datas"


class MetricUnit(StrEnum):
    """How the value of a metric must be read."""

    COUNT = "count"
    PERCENT = "percent"
    AVERAGE = "average"


@dataclass(frozen=True)
class Metric:
    """A number computed in SQL. ``rating`` is set when it is about one rating only."""

    id: str
    label: str
    value: float
    unit: MetricUnit
    reviews_counted: int
    period: Period = Period()
    rating: int | None = None

    @property
    def exact_value(self) -> int | float:
        """Counts are integers, never 26.0."""
        return int(self.value) if self.unit == MetricUnit.COUNT else self.value

    @property
    def display_value(self) -> str:
        """The value as it must be written in Brazilian Portuguese: 1.234, 3,16 or 41,11%."""
        text = f"{self.value:,.0f}" if self.value == int(self.value) else f"{self.value:,.2f}"
        if self.unit == MetricUnit.AVERAGE:
            text = f"{self.value:,.2f}"
        text = text.replace(",", " ").replace(".", ",").replace(" ", ".")
        return f"{text}%" if self.unit == MetricUnit.PERCENT else text


@dataclass(frozen=True)
class ReviewStatistics:
    """Result of the metrics query. Sentiments count only the active analyses."""

    reviews: int
    average_rating: float | None
    ratings: dict[int, int]
    analyzed: int
    sentiments: dict[str, int]
    sentiment_percentages: dict[str, float]


@dataclass(frozen=True)
class IssueCount:
    """Reviews with at least one negative aspect of the category."""

    category: AspectCategory
    reviews: int
    percentage: float


@dataclass(frozen=True)
class IssueStatistics:
    """Most criticized aspects among the ``analyzed`` reviews, most frequent first."""

    analyzed: int
    issues: list[IssueCount]


@dataclass(frozen=True)
class Coverage:
    """How much of the restaurant's data the tools can see."""

    reviews: int
    without_analysis: int
    without_vector: int

    def warnings(self, *, analysis: bool, vectors: bool) -> list[str]:
        """Explain what is missing, in the parts that were used."""
        warnings = []
        if analysis and self.without_analysis:
            warnings.append(
                f"{self.without_analysis} de {self.reviews} avaliações do restaurante "
                "ainda não têm análise e ficam fora dos números de sentimento e de críticas."
            )
        if vectors and self.without_vector:
            warnings.append(
                f"{self.without_vector} de {self.reviews} avaliações do restaurante "
                "ainda não têm vetor e ficam fora da busca."
            )
        return warnings


@dataclass
class Evidence:
    """Everything retrieved for one question, by the identifier used to cite it."""

    reviews: dict[UUID, Review] = field(default_factory=dict)
    metrics: dict[str, Metric] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return not self.reviews and not self.metrics


@dataclass(frozen=True)
class Claim:
    """A statement whose sources were verified."""

    text: str
    reviews: list[Review]
    metrics: list[Metric]


SUPPORT_NOT_CHECKED_WARNING = "O sentido das afirmações não foi conferido."


@dataclass(frozen=True)
class Answer:
    """The verified answer. ``claims`` is empty when there is no data."""

    status: AnswerStatus
    claims: list[Claim]
    coverage: Coverage
    # Tools that could not see every review, as a reason to warn the reader.
    missing_analysis: bool
    missing_vectors: bool
    tools: list[str]
    usage: TokenUsage
    # Results of the optional check of the meaning. Both stay as they are when it is off.
    unsupported_claims: int = 0
    support_check_failed: bool = False

    @property
    def warnings(self) -> list[str]:
        """Everything the reader must know about what is missing or was not checked."""
        warnings = self.coverage.warnings(
            analysis=self.missing_analysis, vectors=self.missing_vectors
        )
        if self.unsupported_claims == 1:
            warnings.append("1 afirmação foi retirada, porque a fonte citada não a sustenta.")
        elif self.unsupported_claims:
            warnings.append(
                f"{self.unsupported_claims} afirmações foram retiradas, "
                "porque as fontes citadas não as sustentam."
            )
        if self.support_check_failed:
            warnings.append(SUPPORT_NOT_CHECKED_WARNING)
        return warnings
