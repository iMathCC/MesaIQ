"""Translation of application errors into HTTP responses."""

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from mesaiq.application.ports.embedding_provider import EmbeddingProviderError
from mesaiq.application.ports.llm_provider import (
    LLMInvalidResponseError,
    LLMProviderError,
    LLMTimeoutError,
)
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.exceptions import ImportJobNotFoundError

logger = logging.getLogger(__name__)

NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {"description": "Resource not found"}
}
EMBEDDING_ERROR_RESPONSE: dict[int | str, dict[str, Any]] = {
    status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Embedding model unavailable"}
}

ANSWER_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_502_BAD_GATEWAY: {"description": "The model's answer was refused"},
    status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "A model is unavailable or out of quota"},
    status.HTTP_504_GATEWAY_TIMEOUT: {"description": "The answer took too long"},
}


def register_error_handlers(app: FastAPI) -> None:
    """Answer without internal details, nor text of the request or of a provider."""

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

    # Starlette picks the handler of the most specific class. The use case has logged them.
    @app.exception_handler(LLMInvalidResponseError)
    async def llm_answer_refused(_: Request, __: LLMInvalidResponseError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"detail": "The model's answer was refused."},
        )

    @app.exception_handler(LLMTimeoutError)
    async def llm_timeout(_: Request, __: LLMTimeoutError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            content={"detail": "The answer took too long."},
        )

    @app.exception_handler(LLMProviderError)
    async def llm_unavailable(_: Request, __: LLMProviderError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "LLM provider unavailable or out of quota."},
        )
