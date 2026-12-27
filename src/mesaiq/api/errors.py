"""Translation of application errors into HTTP responses."""

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.exceptions import ImportJobNotFoundError

NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {"description": "Resource not found"}
}


def register_error_handlers(app: FastAPI) -> None:
    """Answer 404 for missing resources and 422 for invalid requests."""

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
