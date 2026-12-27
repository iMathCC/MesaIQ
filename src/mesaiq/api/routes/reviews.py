"""API routes for reading reviews and their analyses."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from mesaiq.api.dependencies import get_list_reviews_use_case
from mesaiq.api.errors import NOT_FOUND_RESPONSE
from mesaiq.application.dtos.reviews import ReviewPage, ReviewWithAnalysis
from mesaiq.application.use_cases.list_reviews import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    ListReviewsUseCase,
)
from mesaiq.domain.entities.review_analysis import ReviewAnalysis
from mesaiq.domain.enums import AnalysisStatus, AspectCategory, Sentiment

MAX_OFFSET = 2**31 - 1

router = APIRouter(prefix="/restaurants", tags=["reviews"])


class AspectResponse(BaseModel):
    """An aspect mentioned in the review."""

    category: AspectCategory
    sentiment: Sentiment
    evidence: str


class AnalysisResponse(BaseModel):
    """The analysis of a review; result fields are null until it is COMPLETED."""

    status: AnalysisStatus
    provider_name: str
    model_name: str
    prompt_version: str
    overall_sentiment: Sentiment | None
    summary: str | None
    aspects: list[AspectResponse]
    error_summary: str | None
    finished_at: datetime | None

    @classmethod
    def from_entity(cls, analysis: ReviewAnalysis) -> "AnalysisResponse":
        return cls(
            status=analysis.status,
            provider_name=analysis.provider_name,
            model_name=analysis.model_name,
            prompt_version=analysis.prompt_version,
            overall_sentiment=analysis.overall_sentiment,
            summary=analysis.summary,
            aspects=[
                AspectResponse(category=a.category, sentiment=a.sentiment, evidence=a.evidence)
                for a in analysis.aspects
            ],
            error_summary=analysis.error_summary,
            finished_at=analysis.finished_at,
        )


class ReviewResponse(BaseModel):
    """A review with its current analysis."""

    id: UUID
    source_system: str
    external_id: str
    rating: int
    content: str
    reviewed_at: datetime
    imported_at: datetime
    analysis: AnalysisResponse | None = Field(
        description="Analysis for the active AI configuration, or null if there is none"
    )

    @classmethod
    def from_dto(cls, item: ReviewWithAnalysis) -> "ReviewResponse":
        review = item.review
        return cls(
            id=review.id,
            source_system=review.source_system,
            external_id=review.external_id,
            rating=review.rating,
            content=review.content,
            reviewed_at=review.reviewed_at,
            imported_at=review.imported_at,
            analysis=AnalysisResponse.from_entity(item.analysis) if item.analysis else None,
        )


class ReviewPageResponse(BaseModel):
    """One page of reviews; ``total`` counts all reviews of the restaurant."""

    items: list[ReviewResponse]
    total: int
    limit: int
    offset: int

    @classmethod
    def from_dto(cls, page: ReviewPage) -> "ReviewPageResponse":
        return cls(
            items=[ReviewResponse.from_dto(item) for item in page.items],
            total=page.total,
            limit=page.limit,
            offset=page.offset,
        )


@router.get(
    "/{restaurant_id}/reviews",
    response_model=ReviewPageResponse,
    responses=NOT_FOUND_RESPONSE,
    summary="List reviews with their current analysis",
)
async def list_reviews(
    restaurant_id: UUID,
    use_case: Annotated[ListReviewsUseCase, Depends(get_list_reviews_use_case)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
) -> ReviewPageResponse:
    """List the reviews of a restaurant, newest first."""
    page = await use_case.execute(restaurant_id=restaurant_id, limit=limit, offset=offset)
    return ReviewPageResponse.from_dto(page)
