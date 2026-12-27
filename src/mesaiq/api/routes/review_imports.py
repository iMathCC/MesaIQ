"""API routes for review management and CSV import."""

import logging
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    UploadFile,
    status,
)
from pydantic import BaseModel

from mesaiq.api.dependencies import (
    get_get_import_job_use_case,
    get_import_reviews_use_case,
    get_settings_dep,
)
from mesaiq.api.errors import NOT_FOUND_RESPONSE
from mesaiq.application.dtos.import_reviews import ImportReviewsResult
from mesaiq.application.use_cases.get_import_job import GetImportJobUseCase
from mesaiq.application.use_cases.import_reviews import (
    ImportReviewsUseCase,
    RestaurantNotFoundError,
)
from mesaiq.config import Settings
from mesaiq.domain.entities.import_job import ImportJob
from mesaiq.domain.enums import ImportJobStatus

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/restaurants",
    tags=["reviews"],
)


@router.post(
    "/{restaurant_id}/reviews/imports",
    response_model=ImportReviewsResult,
    status_code=status.HTTP_201_CREATED,
    summary="Import customer reviews via CSV file",
)
async def import_reviews(
    restaurant_id: UUID,
    file: Annotated[UploadFile, File(description="CSV file with customer reviews")],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    use_case: Annotated[ImportReviewsUseCase, Depends(get_import_reviews_use_case)],
) -> ImportReviewsResult:
    """Upload and process a CSV file containing reviews for a restaurant.

    Validates:
    - Target restaurant existence (404 if not found).
    - File presence and CSV extension (.csv).
    - File size within configured limit (413 if exceeded).
    - Structured deduplication and row validation.
    """
    # 1. Validate filename / extension
    filename = file.filename or ""
    if not filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid file format. File must have a .csv extension.",
        )

    # 2. Read content enforcing size limit
    max_size = settings.max_upload_size_bytes
    # Read chunk-by-chunk to prevent loading unlimited content into memory
    content_chunks: list[bytes] = []
    total_read = 0
    chunk_size = 64 * 1024  # 64 KB chunks

    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total_read += len(chunk)
        if total_read > max_size:
            max_mb = max_size // (1024 * 1024)
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"File exceeds maximum allowed size of {max_size} bytes ({max_mb} MB).",
            )
        content_chunks.append(chunk)

    content = b"".join(content_chunks)

    # 3. Delegate to the application use case
    try:
        result = await use_case.execute(
            restaurant_id=restaurant_id,
            filename=filename,
            content=content,
        )
    except RestaurantNotFoundError as err:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant with ID '{restaurant_id}' was not found.",
        ) from err
    except Exception as exc:
        logger.error(
            "Unexpected error importing reviews for restaurant %s: %s",
            restaurant_id,
            exc,
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while processing the import.",
        ) from exc

    return result


class ImportJobResponse(BaseModel):
    """Audit record of one CSV import."""

    id: UUID
    restaurant_id: UUID
    status: ImportJobStatus
    rows_total: int
    rows_imported: int
    rows_skipped: int
    rows_rejected: int
    error_summary: str | None
    started_at: datetime
    finished_at: datetime | None

    @classmethod
    def from_entity(cls, job: ImportJob) -> "ImportJobResponse":
        return cls(
            id=job.id,
            restaurant_id=job.restaurant_id,
            status=job.status,
            rows_total=job.rows_total,
            rows_imported=job.rows_imported,
            rows_skipped=job.rows_skipped,
            rows_rejected=job.rows_rejected,
            error_summary=job.error_summary,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )


@router.get(
    "/{restaurant_id}/reviews/imports/{job_id}",
    response_model=ImportJobResponse,
    responses=NOT_FOUND_RESPONSE,
    summary="Get an import job",
)
async def get_import_job(
    restaurant_id: UUID,
    job_id: UUID,
    use_case: Annotated[GetImportJobUseCase, Depends(get_get_import_job_use_case)],
) -> ImportJobResponse:
    """Return the status and counters of one import of this restaurant."""
    job = await use_case.execute(restaurant_id=restaurant_id, job_id=job_id)
    return ImportJobResponse.from_entity(job)
