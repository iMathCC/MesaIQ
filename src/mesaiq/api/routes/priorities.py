"""API routes for the monthly report of what customers criticize most."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from mesaiq.api.dependencies import get_list_report_months_use_case, get_priorities_use_case
from mesaiq.api.errors import NOT_FOUND_RESPONSE
from mesaiq.application.dtos.priorities import (
    CategoryReport,
    CriticismEvidence,
    MonthCount,
    PriorityReport,
)
from mesaiq.application.services.trend import Trend, TrendDirection
from mesaiq.application.use_cases.get_priorities import (
    DEFAULT_EVIDENCE_LIMIT,
    MAX_EVIDENCE_LIMIT,
    GetPrioritiesUseCase,
    ListReportMonthsUseCase,
)
from mesaiq.domain.enums import AspectCategory
from mesaiq.domain.exceptions import InvalidMonthError
from mesaiq.domain.month import Month

router = APIRouter(prefix="/restaurants", tags=["priorities"])

_TREND_LABELS = {
    TrendDirection.UP: "subiu",
    TrendDirection.DOWN: "caiu",
    TrendDirection.NO_CLEAR_CHANGE: "sem mudança clara",
    TrendDirection.NOT_COMPARABLE: "sem comparação",
}


def _points(value: float | None) -> float | None:
    # Adding zero turns -0.0 into 0.0.
    return None if value is None else round(value, 2) + 0.0


class MonthResponse(BaseModel):
    """Reviews published in a month, in UTC."""

    month: str = Field(description="YYYY-MM")
    reviews: int
    analyzed: int
    without_analysis: int

    @classmethod
    def from_dto(cls, count: MonthCount) -> "MonthResponse":
        return cls(
            month=str(count.month),
            reviews=count.reviews,
            analyzed=count.analyzed,
            without_analysis=count.without_analysis,
        )


class MonthListResponse(BaseModel):
    """Months with reviews, newest first."""

    items: list[MonthResponse]


class TrendResponse(BaseModel):
    """Change since the previous month, in percentage points, with its 95% interval."""

    direction: TrendDirection
    label: str
    difference: float | None
    lower: float | None
    upper: float | None

    @classmethod
    def from_dto(cls, trend: Trend) -> "TrendResponse":
        return cls(
            direction=trend.direction,
            label=_TREND_LABELS[trend.direction],
            difference=_points(trend.difference),
            lower=_points(trend.lower),
            upper=_points(trend.upper),
        )


class EvidenceResponse(BaseModel):
    """A review with the criticism. The texts come from customers and are not trusted."""

    id: UUID
    external_id: str
    source_system: str
    rating: int
    reviewed_at: datetime
    content: str
    excerpts: list[str]

    @classmethod
    def from_dto(cls, evidence: CriticismEvidence) -> "EvidenceResponse":
        review = evidence.review
        return cls(
            id=review.id,
            external_id=review.external_id,
            source_system=review.source_system,
            rating=review.rating,
            reviewed_at=review.reviewed_at,
            content=review.content,
            excerpts=evidence.excerpts,
        )


class CategoryResponse(BaseModel):
    """A category in both months. ``evidence`` is a part of the ``reviews`` counted."""

    category: AspectCategory
    reviews: int = Field(description="Analyzed reviews of the month that criticize it")
    percentage: float
    average_rating: float | None = Field(description="Of the reviews that criticize it")
    previous_reviews: int
    previous_percentage: float | None
    trend: TrendResponse
    evidence: list[EvidenceResponse]

    @classmethod
    def from_dto(cls, report: CategoryReport) -> "CategoryResponse":
        return cls(
            category=report.category,
            reviews=report.reviews,
            percentage=report.percentage,
            average_rating=report.average_rating,
            previous_reviews=report.previous_reviews,
            previous_percentage=report.previous_percentage,
            trend=TrendResponse.from_dto(report.trend),
            evidence=[EvidenceResponse.from_dto(item) for item in report.evidence],
        )


class PrioritiesResponse(BaseModel):
    """What customers criticize most in a month: the order is of frequency, not severity."""

    month: MonthResponse | None = Field(description="The month used; null without any review")
    previous_month: MonthResponse | None
    warnings: list[str]
    priorities: list[CategoryResponse]
    other: CategoryResponse | None = Field(description="Mixed subjects, out of the order")
    without_criticism: list[CategoryResponse]

    @classmethod
    def from_dto(cls, report: PriorityReport) -> "PrioritiesResponse":
        return cls(
            month=MonthResponse.from_dto(report.month) if report.month else None,
            previous_month=(
                MonthResponse.from_dto(report.previous_month) if report.previous_month else None
            ),
            warnings=report.warnings,
            priorities=[CategoryResponse.from_dto(item) for item in report.priorities],
            other=CategoryResponse.from_dto(report.other) if report.other else None,
            without_criticism=[
                CategoryResponse.from_dto(item) for item in report.without_criticism
            ],
        )


@router.get(
    "/{restaurant_id}/priorities",
    response_model=PrioritiesResponse,
    responses=NOT_FOUND_RESPONSE,
    summary="Report the most criticized categories of a month",
)
async def get_priorities(
    restaurant_id: UUID,
    use_case: Annotated[GetPrioritiesUseCase, Depends(get_priorities_use_case)],
    month: Annotated[str | None, Query(description="YYYY-MM, in UTC")] = None,
    evidence_limit: Annotated[int, Query(ge=1, le=MAX_EVIDENCE_LIMIT)] = DEFAULT_EVIDENCE_LIMIT,
) -> PrioritiesResponse:
    """Compare a month with the one before. Without ``month``, choose the newest useful one."""
    try:
        chosen = None if month is None else Month.parse(month)
    except InvalidMonthError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    report = await use_case.execute(
        restaurant_id=restaurant_id, month=chosen, evidence_limit=evidence_limit
    )
    return PrioritiesResponse.from_dto(report)


@router.get(
    "/{restaurant_id}/priorities/months",
    response_model=MonthListResponse,
    responses=NOT_FOUND_RESPONSE,
    summary="List the months with reviews",
)
async def list_report_months(
    restaurant_id: UUID,
    use_case: Annotated[ListReportMonthsUseCase, Depends(get_list_report_months_use_case)],
) -> MonthListResponse:
    """List the months that the report can use, newest first."""
    months = await use_case.execute(restaurant_id=restaurant_id)
    return MonthListResponse(items=[MonthResponse.from_dto(count) for count in months])
