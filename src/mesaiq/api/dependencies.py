"""FastAPI dependency providers: the composition root of the HTTP layer.

This is the only place in the API package that knows about concrete
infrastructure adapters. Routes receive ready-to-use application use cases
and never instantiate repositories, parsers or SDK clients themselves.
"""

from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, status
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.ports.answer_provider import AnswerProvider
from mesaiq.application.ports.embedding_provider import EmbeddingProvider
from mesaiq.application.ports.support_provider import SupportProvider
from mesaiq.application.ports.unit_of_work import ReportUnitOfWork, UnitOfWork
from mesaiq.application.use_cases.answer_question import (
    ANSWER_TIMEOUT_SECONDS,
    AnswerQuestionUseCase,
)
from mesaiq.application.use_cases.create_restaurant import CreateRestaurantUseCase
from mesaiq.application.use_cases.generate_embeddings import GenerateEmbeddingsUseCase
from mesaiq.application.use_cases.get_import_job import GetImportJobUseCase
from mesaiq.application.use_cases.get_priorities import (
    GetPrioritiesUseCase,
    ListReportMonthsUseCase,
)
from mesaiq.application.use_cases.get_restaurant import GetRestaurantUseCase
from mesaiq.application.use_cases.import_reviews import ImportReviewsUseCase
from mesaiq.application.use_cases.list_restaurants import ListRestaurantsUseCase
from mesaiq.application.use_cases.list_reviews import ListReviewsUseCase
from mesaiq.application.use_cases.process_pending_reviews import ProcessPendingReviewsUseCase
from mesaiq.application.use_cases.search_reviews import SearchReviewsUseCase
from mesaiq.config import Settings
from mesaiq.infrastructure.ai.gemini_adapter import (
    PROVIDER_NAME,
    GeminiAnswerAdapter,
    GeminiLLMAdapter,
    GeminiSupportAdapter,
)
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from mesaiq.infrastructure.parsers.csv_review_parser import CsvReviewParserImpl


def get_settings_dep(request: Request) -> Settings:
    """Retrieve app settings from FastAPI app state."""
    settings: Settings = request.app.state.settings
    return settings


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Provide a request-scoped session and always close it afterwards."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as session:
        yield session


def get_uow_factory(request: Request) -> Callable[[], ReportUnitOfWork]:
    """Provide a UnitOfWork factory bound to the application's session factory."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory

    def factory() -> ReportUnitOfWork:
        return SqlAlchemyUnitOfWork(session_factory)

    return factory


def get_import_reviews_use_case(
    uow_factory: Annotated[Callable[[], UnitOfWork], Depends(get_uow_factory)],
) -> ImportReviewsUseCase:
    """Assemble the review import use case with its concrete adapters."""
    return ImportReviewsUseCase(uow_factory=uow_factory, parser=CsvReviewParserImpl())


def get_create_restaurant_use_case(
    uow_factory: Annotated[Callable[[], UnitOfWork], Depends(get_uow_factory)],
) -> CreateRestaurantUseCase:
    """Assemble the restaurant registration use case."""
    return CreateRestaurantUseCase(uow_factory)


def get_get_restaurant_use_case(
    uow_factory: Annotated[Callable[[], UnitOfWork], Depends(get_uow_factory)],
) -> GetRestaurantUseCase:
    """Assemble the restaurant reading use case."""
    return GetRestaurantUseCase(uow_factory)


def get_list_restaurants_use_case(
    uow_factory: Annotated[Callable[[], UnitOfWork], Depends(get_uow_factory)],
) -> ListRestaurantsUseCase:
    """Assemble the restaurant listing use case."""
    return ListRestaurantsUseCase(uow_factory)


def get_get_import_job_use_case(
    uow_factory: Annotated[Callable[[], UnitOfWork], Depends(get_uow_factory)],
) -> GetImportJobUseCase:
    """Assemble the import job reading use case."""
    return GetImportJobUseCase(uow_factory)


def get_analysis_config(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> AnalysisConfig:
    """Return the active AI configuration, which defines the current analysis."""
    return AnalysisConfig(
        provider_name=settings.analysis_provider_name,
        model_name=settings.analysis_model_name,
        prompt_version=settings.analysis_prompt_version,
    )


def get_list_reviews_use_case(
    uow_factory: Annotated[Callable[[], UnitOfWork], Depends(get_uow_factory)],
    config: Annotated[AnalysisConfig, Depends(get_analysis_config)],
) -> ListReviewsUseCase:
    """Assemble the review listing use case."""
    return ListReviewsUseCase(uow_factory, config)


def get_priorities_use_case(
    uow_factory: Annotated[Callable[[], ReportUnitOfWork], Depends(get_uow_factory)],
    config: Annotated[AnalysisConfig, Depends(get_analysis_config)],
) -> GetPrioritiesUseCase:
    """Assemble the monthly report use case, which needs no model."""
    return GetPrioritiesUseCase(uow_factory, config)


def get_list_report_months_use_case(
    uow_factory: Annotated[Callable[[], ReportUnitOfWork], Depends(get_uow_factory)],
    config: Annotated[AnalysisConfig, Depends(get_analysis_config)],
) -> ListReportMonthsUseCase:
    """Assemble the use case that lists the months of the report."""
    return ListReportMonthsUseCase(uow_factory, config)


def _gemini_api_key(settings: Settings) -> SecretStr:
    """Return the configured key; 503 when the provider is not configured."""
    if settings.analysis_provider_name != PROVIDER_NAME or settings.gemini_api_key is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="LLM provider is not configured.",
        )
    return settings.gemini_api_key


def get_process_pending_reviews_use_case(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    config: Annotated[AnalysisConfig, Depends(get_analysis_config)],
    uow_factory: Annotated[Callable[[], UnitOfWork], Depends(get_uow_factory)],
) -> ProcessPendingReviewsUseCase:
    """Assemble the LLM analysis use case; 503 when the provider is not configured."""
    llm = GeminiLLMAdapter(
        api_key=_gemini_api_key(settings),
        model_name=settings.analysis_model_name,
        request_timeout_seconds=settings.llm_request_timeout_seconds,
    )
    return ProcessPendingReviewsUseCase(
        uow_factory=uow_factory,
        llm=llm,
        config=config,
        max_attempts=settings.analysis_max_attempts,
        processing_timeout_seconds=settings.analysis_processing_timeout_seconds,
    )


def get_embedding_provider(request: Request) -> EmbeddingProvider:
    """Provide the application's single embedding provider, which holds the loaded model."""
    provider: EmbeddingProvider = request.app.state.embedding_provider
    return provider


def get_generate_embeddings_use_case(
    uow_factory: Annotated[Callable[[], UnitOfWork], Depends(get_uow_factory)],
    provider: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
) -> GenerateEmbeddingsUseCase:
    """Assemble the vector generation use case."""
    return GenerateEmbeddingsUseCase(uow_factory, provider)


def get_search_reviews_use_case(
    uow_factory: Annotated[Callable[[], UnitOfWork], Depends(get_uow_factory)],
    provider: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
) -> SearchReviewsUseCase:
    """Assemble the semantic search use case."""
    return SearchReviewsUseCase(uow_factory, provider)


def get_answer_provider(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> AnswerProvider:
    """Provide the model that answers questions; 503 when it is not configured."""
    return GeminiAnswerAdapter(
        api_key=_gemini_api_key(settings),
        model_name=settings.analysis_model_name,
        request_timeout_seconds=ANSWER_TIMEOUT_SECONDS,
    )


def get_support_provider(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> SupportProvider | None:
    """Provide the model that checks the answers; None when the check is off."""
    if not settings.support_check_enabled:
        return None
    return GeminiSupportAdapter(
        api_key=_gemini_api_key(settings),
        model_name=settings.support_model_name,
        request_timeout_seconds=ANSWER_TIMEOUT_SECONDS,
    )


def get_answer_question_use_case(
    uow_factory: Annotated[Callable[[], UnitOfWork], Depends(get_uow_factory)],
    provider: Annotated[AnswerProvider, Depends(get_answer_provider)],
    embeddings: Annotated[EmbeddingProvider, Depends(get_embedding_provider)],
    config: Annotated[AnalysisConfig, Depends(get_analysis_config)],
    support: Annotated[SupportProvider | None, Depends(get_support_provider)],
) -> AnswerQuestionUseCase:
    """Assemble the use case that answers questions with sources."""
    return AnswerQuestionUseCase(uow_factory, provider, embeddings, config, support=support)


# The interface at /app is mounted, so its events do not go through ``Depends``.


def build_list_restaurants_use_case(app: FastAPI) -> ListRestaurantsUseCase:
    """Assemble the restaurant listing use case for the interface."""
    return ListRestaurantsUseCase(lambda: SqlAlchemyUnitOfWork(app.state.session_factory))


def build_get_priorities_use_case(app: FastAPI) -> GetPrioritiesUseCase:
    """Assemble the monthly report use case for the interface. It needs no key."""
    return GetPrioritiesUseCase(
        lambda: SqlAlchemyUnitOfWork(app.state.session_factory),
        get_analysis_config(app.state.settings),
    )


def build_list_report_months_use_case(app: FastAPI) -> ListReportMonthsUseCase:
    """Assemble the use case that lists the months of the report for the interface."""
    return ListReportMonthsUseCase(
        lambda: SqlAlchemyUnitOfWork(app.state.session_factory),
        get_analysis_config(app.state.settings),
    )


def build_answer_question_use_case(app: FastAPI) -> AnswerQuestionUseCase | None:
    """Assemble the answering use case for the interface; None when there is no key."""
    settings: Settings = app.state.settings
    try:
        provider = get_answer_provider(settings)
    except HTTPException:
        return None
    return get_answer_question_use_case(
        lambda: SqlAlchemyUnitOfWork(app.state.session_factory),
        provider,
        app.state.embedding_provider,
        get_analysis_config(settings),
        get_support_provider(settings),
    )
