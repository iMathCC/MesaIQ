"""API routes for triggering LLM review analysis."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from mesaiq.api.dependencies import get_process_pending_reviews_use_case, get_settings_dep
from mesaiq.api.errors import NOT_FOUND_RESPONSE
from mesaiq.application.dtos.analysis import ProcessPendingResult, StopReason
from mesaiq.application.use_cases.process_pending_reviews import ProcessPendingReviewsUseCase
from mesaiq.config import Settings

router = APIRouter(prefix="/restaurants", tags=["analyses"])


class ProcessAnalysesResponse(BaseModel):
    """Outcome counters of one analysis run."""

    recovered_stale: int
    reserved: int
    completed: int
    failed: int
    discarded: int
    released: int = Field(description="Reviews given back without spending an attempt")
    stop_reason: StopReason | None = Field(
        description="Why the run stopped early: the provider refused for quota or for the key. "
        "The other reviews were not touched. Null when the run was not interrupted"
    )

    @classmethod
    def from_result(cls, result: ProcessPendingResult) -> "ProcessAnalysesResponse":
        return cls(
            recovered_stale=result.recovered_stale,
            reserved=result.reserved,
            completed=result.completed,
            failed=result.failed,
            discarded=result.discarded,
            released=result.released,
            stop_reason=result.stop_reason,
        )


@router.post(
    "/{restaurant_id}/analyses/process",
    response_model=ProcessAnalysesResponse,
    status_code=status.HTTP_200_OK,
    responses=NOT_FOUND_RESPONSE,
    summary="Analyze pending reviews with the active LLM configuration",
)
async def process_pending_reviews(
    restaurant_id: UUID,
    settings: Annotated[Settings, Depends(get_settings_dep)],
    use_case: Annotated[
        ProcessPendingReviewsUseCase, Depends(get_process_pending_reviews_use_case)
    ],
    limit: Annotated[int | None, Query(ge=1, le=100)] = None,
) -> ProcessAnalysesResponse:
    """Process up to ``limit`` pending reviews (default: ``analysis_batch_limit``)."""
    result = await use_case.execute(
        restaurant_id=restaurant_id,
        limit=limit or settings.analysis_batch_limit,
    )
    return ProcessAnalysesResponse.from_result(result)
