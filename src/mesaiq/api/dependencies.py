"""FastAPI dependency providers: the composition root of the HTTP layer.

This is the only place in the API package that knows about concrete
infrastructure adapters. Routes receive ready-to-use application use cases
and never instantiate repositories, parsers or SDK clients themselves.
"""

from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from mesaiq.application.ports.unit_of_work import UnitOfWork
from mesaiq.application.use_cases.import_reviews import ImportReviewsUseCase
from mesaiq.config import Settings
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


def get_uow_factory(request: Request) -> Callable[[], UnitOfWork]:
    """Provide a UnitOfWork factory bound to the application's session factory."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory

    def factory() -> UnitOfWork:
        return SqlAlchemyUnitOfWork(session_factory)

    return factory


def get_import_reviews_use_case(
    uow_factory: Annotated[Callable[[], UnitOfWork], Depends(get_uow_factory)],
) -> ImportReviewsUseCase:
    """Assemble the review import use case with its concrete adapters."""
    return ImportReviewsUseCase(uow_factory=uow_factory, parser=CsvReviewParserImpl())
