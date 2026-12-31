"""FastAPI application factory and command-line entry point."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from importlib.metadata import version

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.middleware.trustedhost import TrustedHostMiddleware

from mesaiq.api.dependencies import (
    build_answer_question_use_case,
    build_get_priorities_use_case,
    build_list_report_months_use_case,
    build_list_restaurants_use_case,
    get_analysis_config,
)
from mesaiq.api.errors import register_error_handlers
from mesaiq.api.health import router as health_router
from mesaiq.api.routes.answers import router as answers_router
from mesaiq.api.routes.priorities import router as priorities_router
from mesaiq.api.routes.restaurants import router as restaurants_router
from mesaiq.api.routes.review_analyses import router as review_analyses_router
from mesaiq.api.routes.review_imports import router as review_imports_router
from mesaiq.api.routes.reviews import router as reviews_router
from mesaiq.api.routes.semantic_search import router as semantic_search_router
from mesaiq.application.use_cases.recover_stale_import_jobs import (
    RecoverStaleImportJobsUseCase,
)
from mesaiq.config import Settings, get_settings
from mesaiq.infrastructure.ai.local_embedding_adapter import LocalEmbeddingAdapter
from mesaiq.infrastructure.database.session import create_engine, create_session_factory
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork

logger = logging.getLogger(__name__)

# There is no login, so a site could point its own domain to 127.0.0.1 and use the API through
# the browser (DNS rebinding). The browser then sends that domain as the host.
LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]")

API_VERSION = version("mesaiq")  # the only source is pyproject.toml
API_DESCRIPTION = (
    "MesaIQ transforma avaliações de restaurantes em inteligência acionável, "
    "combinando métricas determinísticas e análise semântica fundamentada."
)


def _configure_logging(log_level: str) -> None:
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )


async def _recover_stale_imports(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Fail ImportJobs left in PROCESSING by a previous crashed process.

    Best effort: an unavailable database must not prevent the app from booting
    (readiness reports it), so failures are only logged.
    """
    use_case = RecoverStaleImportJobsUseCase(
        uow_factory=lambda: SqlAlchemyUnitOfWork(session_factory),
        timeout_seconds=settings.import_processing_timeout_seconds,
    )
    try:
        await use_case.execute()
    except Exception:
        logger.warning("Could not recover stale import jobs at startup", exc_info=True)


def _mount_ui(app: FastAPI, settings: Settings) -> None:
    """Mount the optional interface. Without Gradio, only the API is served."""
    try:
        from mesaiq.presentation.app import mount_ui
    except ModuleNotFoundError as exc:
        if exc.name != "gradio":
            raise
        logger.warning(
            "MESAIQ_UI_ENABLED is on, but Gradio is not installed. Run: uv sync --extra ui"
        )
        return
    mount_ui(
        app,
        partial(build_list_restaurants_use_case, app),
        partial(build_answer_question_use_case, app),
        partial(build_get_priorities_use_case, app),
        partial(build_list_report_months_use_case, app),
        get_analysis_config(settings),
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application."""
    app_settings = settings or get_settings()
    _configure_logging(app_settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(app_settings)
        app.state.settings = app_settings
        app.state.db_engine = engine
        app.state.session_factory = create_session_factory(engine)
        # Creating the adapter is cheap: the model is only loaded on the first use.
        app.state.embedding_provider = embedding_provider = LocalEmbeddingAdapter()
        await _recover_stale_imports(app_settings, app.state.session_factory)
        try:
            yield
        finally:
            embedding_provider.close()
            await engine.dispose()

    app = FastAPI(
        title=app_settings.app_name,
        version=API_VERSION,
        description=API_DESCRIPTION,
        lifespan=lifespan,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)
    app.include_router(health_router, prefix="/api/v1")
    app.include_router(restaurants_router, prefix="/api/v1")
    app.include_router(priorities_router, prefix="/api/v1")
    app.include_router(reviews_router, prefix="/api/v1")
    app.include_router(review_imports_router, prefix="/api/v1")
    app.include_router(review_analyses_router, prefix="/api/v1")
    app.include_router(semantic_search_router, prefix="/api/v1")
    app.include_router(answers_router, prefix="/api/v1")
    register_error_handlers(app)
    if app_settings.ui_enabled:
        _mount_ui(app, app_settings)
    return app


def main() -> None:
    """Run the development server through the ``mesaiq`` console script."""
    import uvicorn

    uvicorn.run(
        "mesaiq.main:create_app",
        factory=True,
        host="127.0.0.1",
        port=8000,
    )
