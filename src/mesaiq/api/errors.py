"""Translation of application errors into HTTP responses."""

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from mesaiq.application.ports.embedding_provider import EmbeddingProviderError
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.exceptions import ImportJobNotFoundError

logger = logging.getLogger(__name__)

NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {"description": "Resource not found"}
}
EMBEDDING_ERROR_RESPONSE: dict[int | str, dict[str, Any]] = {
    status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Embedding model unavailable"}
}


def register_error_handlers(app: FastAPI) -> None:
    """Answer 404 for missing resources, 422 for invalid requests and 503 without the model."""

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default handler echoes the rejected input, and fails with 500 when
        # that input cannot be written as JSON (NaN, lone surrogates).
        errors = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": errors},
        )

    @app.exception_handler(RestaurantNotFoundError)
    async def restaurant_not_found(_: Request, exc: RestaurantNotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": f"Restaurant with ID '{exc.restaurant_id}' was not found."},
        )

    @app.exception_handler(ImportJobNotFoundError)
    async def import_job_not_found(_: Request, exc: ImportJobNotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": str(exc)},
        )

    @app.exception_handler(EmbeddingProviderError)
    async def embedding_unavailable(_: Request, exc: EmbeddingProviderError) -> JSONResponse:
        logger.error("Embedding provider failed: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Embedding model unavailable."},
        )
