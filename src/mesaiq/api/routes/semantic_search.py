"""API routes for generating review vectors and searching reviews by meaning."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from mesaiq.api.dependencies import get_generate_embeddings_use_case, get_search_reviews_use_case
from mesaiq.api.errors import EMBEDDING_ERROR_RESPONSE, NOT_FOUND_RESPONSE
from mesaiq.application.dtos.embeddings import SearchHit, SearchResult
from mesaiq.application.services.question import MAX_QUESTION_LENGTH
from mesaiq.application.use_cases.generate_embeddings import (
    DEFAULT_GENERATION_LIMIT,
    MAX_GENERATION_LIMIT,
    GenerateEmbeddingsUseCase,
)
from mesaiq.application.use_cases.search_reviews import (
    DEFAULT_SEARCH_LIMIT,
    MAX_SEARCH_LIMIT,
    SearchReviewsUseCase,
)
from mesaiq.domain.exceptions import DomainException

router = APIRouter(prefix="/restaurants", tags=["search"])


class GenerateEmbeddingsResponse(BaseModel):
    """Outcome of one generation run."""

    generated: int = Field(description="Vectors written by this request")
    pending: int = Field(description="Reviews still without a vector of the active model")


class SearchRequest(BaseModel):
    """A search. The question goes in the body so that it never reaches access logs."""

    question: str = Field(description=f"Not blank, up to {MAX_QUESTION_LENGTH} characters")
    limit: int = Field(default=DEFAULT_SEARCH_LIMIT, ge=1, le=MAX_SEARCH_LIMIT)


class SearchHitResponse(BaseModel):
    """A review found by the search."""

    id: UUID
    source_system: str
    external_id: str
    rating: int
    content: str
    reviewed_at: datetime
    similarity: float = Field(
        description="Cosine similarity. It orders the results, but is not a confidence"
    )

    @classmethod
    def from_dto(cls, hit: SearchHit) -> "SearchHitResponse":
        review = hit.review
        return cls(
            id=review.id,
            source_system=review.source_system,
            external_id=review.external_id,
            rating=review.rating,
            content=review.content,
            reviewed_at=review.reviewed_at,
            similarity=hit.similarity,
        )


class SearchResponse(BaseModel):
    """Closest reviews first. There may be results even when none answers the question."""

    items: list[SearchHitResponse]
    pending: int = Field(description="Reviews left out because they have no vector yet")

    @classmethod
    def from_dto(cls, result: SearchResult) -> "SearchResponse":
        return cls(
            items=[SearchHitResponse.from_dto(hit) for hit in result.hits],
            pending=result.pending,
        )


@router.post(
    "/{restaurant_id}/embeddings/generate",
    response_model=GenerateEmbeddingsResponse,
    responses=NOT_FOUND_RESPONSE | EMBEDDING_ERROR_RESPONSE,
    summary="Generate the missing review vectors with the local model",
)
async def generate_embeddings(
    restaurant_id: UUID,
    use_case: Annotated[GenerateEmbeddingsUseCase, Depends(get_generate_embeddings_use_case)],
    limit: Annotated[int, Query(ge=1, le=MAX_GENERATION_LIMIT)] = DEFAULT_GENERATION_LIMIT,
) -> GenerateEmbeddingsResponse:
    """Process up to ``limit`` reviews. Repeat until ``pending`` is zero."""
    result = await use_case.execute(restaurant_id=restaurant_id, limit=limit)
    return GenerateEmbeddingsResponse(generated=result.generated, pending=result.pending)


@router.post(
    "/{restaurant_id}/reviews/search",
    response_model=SearchResponse,
    responses=NOT_FOUND_RESPONSE | EMBEDDING_ERROR_RESPONSE,
    summary="Search the reviews of a restaurant by meaning",
)
async def search_reviews(
    restaurant_id: UUID,
    payload: SearchRequest,
    use_case: Annotated[SearchReviewsUseCase, Depends(get_search_reviews_use_case)],
) -> SearchResponse:
    """Return the reviews closest to the question."""
    try:
        result = await use_case.execute(
            restaurant_id=restaurant_id, question=payload.question, limit=payload.limit
        )
    except DomainException as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return SearchResponse.from_dto(result)
