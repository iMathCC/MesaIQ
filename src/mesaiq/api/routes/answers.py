"""API route for asking one question about the reviews of a restaurant."""

from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from mesaiq.api.dependencies import get_answer_question_use_case
from mesaiq.api.errors import ANSWER_ERROR_RESPONSES, NOT_FOUND_RESPONSE
from mesaiq.application.dtos.answers import Answer, AnswerStatus, Metric, MetricUnit
from mesaiq.application.services.question import MAX_QUESTION_LENGTH
from mesaiq.application.use_cases.answer_question import AnswerQuestionUseCase
from mesaiq.domain.entities.review import Review
from mesaiq.domain.exceptions import DomainException

router = APIRouter(prefix="/restaurants", tags=["answers"])

NO_DATA_MESSAGE = "Não há dados sobre isso nas avaliações deste restaurante."


class QuestionRequest(BaseModel):
    """One question. It goes in the body so that it never reaches access logs."""

    question: str = Field(description=f"Not blank, up to {MAX_QUESTION_LENGTH} characters")


class CitedReviewResponse(BaseModel):
    """A cited review, with the original text from the database."""

    id: UUID
    source_system: str
    external_id: str
    rating: int
    content: str
    reviewed_at: datetime

    @classmethod
    def from_entity(cls, review: Review) -> "CitedReviewResponse":
        return cls(
            id=review.id,
            source_system=review.source_system,
            external_id=review.external_id,
            rating=review.rating,
            content=review.content,
            reviewed_at=review.reviewed_at,
        )


class CitedMetricResponse(BaseModel):
    """A cited number, computed in SQL."""

    id: str
    label: str
    value: int | float
    display_value: str = Field(description="The value in Brazilian format, as in 3,16 or 41,11%")
    unit: MetricUnit
    reviews_counted: int = Field(description="Reviews that entered the calculation")
    period: str = Field(description="The period of the calculation, to be shown with the value")
    start_date: date | None
    end_date: date | None

    @classmethod
    def from_dto(cls, metric: Metric) -> "CitedMetricResponse":
        return cls(
            id=metric.id,
            label=metric.label,
            value=int(metric.value) if metric.unit == MetricUnit.COUNT else metric.value,
            display_value=metric.display_value,
            unit=metric.unit,
            reviews_counted=metric.reviews_counted,
            period=str(metric.period),
            start_date=metric.period.start,
            end_date=metric.period.end,
        )


class ClaimResponse(BaseModel):
    """A statement and the identifiers of the sources it cites."""

    text: str
    review_ids: list[UUID]
    metric_ids: list[str]


class CoverageResponse(BaseModel):
    """Reviews of the restaurant, and those that some tools cannot see."""

    reviews: int
    without_analysis: int
    without_vector: int


class AnswerResponse(BaseModel):
    """A verified answer. The text is written by a model; sources come from the database."""

    status: AnswerStatus
    message: str | None = Field(description="Fixed text, present only when there is no data")
    claims: list[ClaimResponse]
    reviews: list[CitedReviewResponse]
    metrics: list[CitedMetricResponse]
    coverage: CoverageResponse
    warnings: list[str] = Field(description="Reasons why the answer may be incomplete")

    @classmethod
    def from_dto(cls, answer: Answer) -> "AnswerResponse":
        coverage = answer.coverage
        warnings = []
        if answer.missing_analysis:
            warnings.append(
                f"{coverage.without_analysis} de {coverage.reviews} avaliações do restaurante "
                "ainda não têm análise e ficam fora dos números de sentimento e de críticas."
            )
        if answer.missing_vectors:
            warnings.append(
                f"{coverage.without_vector} de {coverage.reviews} avaliações do restaurante "
                "ainda não têm vetor e ficam fora da busca."
            )
        reviews = {review.id: review for claim in answer.claims for review in claim.reviews}
        metrics = {metric.id: metric for claim in answer.claims for metric in claim.metrics}
        return cls(
            status=answer.status,
            message=NO_DATA_MESSAGE if answer.status == AnswerStatus.NO_DATA else None,
            claims=[
                ClaimResponse(
                    text=claim.text,
                    review_ids=[review.id for review in claim.reviews],
                    metric_ids=[metric.id for metric in claim.metrics],
                )
                for claim in answer.claims
            ],
            reviews=[CitedReviewResponse.from_entity(review) for review in reviews.values()],
            metrics=[CitedMetricResponse.from_dto(metric) for metric in metrics.values()],
            coverage=CoverageResponse(
                reviews=coverage.reviews,
                without_analysis=coverage.without_analysis,
                without_vector=coverage.without_vector,
            ),
            warnings=warnings,
        )


@router.post(
    "/{restaurant_id}/answers",
    response_model=AnswerResponse,
    responses=NOT_FOUND_RESPONSE | ANSWER_ERROR_RESPONSES,
    summary="Answer one question with verified sources",
)
async def answer_question(
    restaurant_id: UUID,
    payload: QuestionRequest,
    use_case: Annotated[AnswerQuestionUseCase, Depends(get_answer_question_use_case)],
) -> AnswerResponse:
    """Answer from the reviews of the restaurant only. Nothing is stored or remembered.

    The question and the retrieved reviews are sent to Google. Do not send real customer
    data with an unpaid Gemini key: Google may use it and have it read by people.
    """
    try:
        answer = await use_case.execute(restaurant_id=restaurant_id, question=payload.question)
    except DomainException as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return AnswerResponse.from_dto(answer)
