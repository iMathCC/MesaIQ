"""Typed DTOs for the LLM review analysis flow."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from mesaiq.domain.enums import AspectCategory, Sentiment


class AspectResult(BaseModel):
    """A single aspect extracted by the LLM."""

    model_config = ConfigDict(extra="forbid")

    category: AspectCategory
    sentiment: Sentiment
    evidence: str = Field(
        min_length=1,
        max_length=500,
        description="Trecho literal da avaliação que sustenta o aspecto",
    )


class AnalysisResult(BaseModel):
    """Structured output the LLM must produce for one review."""

    model_config = ConfigDict(extra="forbid")

    overall_sentiment: Sentiment
    summary: str = Field(
        min_length=1,
        max_length=1000,
        description="Resumo objetivo da avaliação em até 2 frases",
    )
    aspects: list[AspectResult] = Field(default_factory=list, max_length=10)


@dataclass(frozen=True)
class AnalysisConfig:
    """Active AI configuration; defines which analysis is the current one."""

    provider_name: str
    model_name: str
    prompt_version: str


@dataclass(frozen=True)
class ReservedAnalysis:
    """A review reserved for analysis by one attempt (see attempt_id fencing)."""

    analysis_id: UUID
    review_id: UUID
    content: str
    attempt_id: UUID
    attempt_count: int


class StopReason(StrEnum):
    """Why a run stopped before the end: the provider would refuse any other review."""

    QUOTA_EXCEEDED = "quota_exceeded"
    INVALID_CREDENTIALS = "invalid_credentials"


@dataclass(frozen=True)
class ProcessPendingResult:
    """Outcome counters of one ProcessPendingReviewsUseCase run.

    ``reserved`` is the sum of completed, failed, discarded and released.
    """

    recovered_stale: int
    reserved: int
    completed: int
    failed: int
    discarded: int
    released: int = 0
    stop_reason: StopReason | None = None
