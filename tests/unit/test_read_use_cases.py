"""Unit tests for the restaurant, import job and review reading use cases."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.use_cases.create_restaurant import CreateRestaurantUseCase
from mesaiq.application.use_cases.get_import_job import GetImportJobUseCase
from mesaiq.application.use_cases.get_restaurant import GetRestaurantUseCase
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.application.use_cases.list_reviews import MAX_PAGE_SIZE, ListReviewsUseCase
from mesaiq.domain.entities.import_job import ImportJob
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.entities.review import Review
from mesaiq.domain.exceptions import EmptyFieldError, ImportJobNotFoundError
from tests.unit.test_use_case_import_reviews import (
    FakeImportJobRepository,
    FakeRestaurantRepository,
    FakeReviewRepository,
    FakeUnitOfWork,
)

CONFIG = AnalysisConfig("gemini", "m1", "v1")


class Env:
    def __init__(self) -> None:
        self.mine = Restaurant(name="Cantina")
        self.other = Restaurant(name="Bistrô")
        self.reviews = FakeReviewRepository()
        self.jobs = FakeImportJobRepository()
        self.uow = FakeUnitOfWork(
            FakeRestaurantRepository({self.mine.id: self.mine, self.other.id: self.other}),
            self.reviews,
            self.jobs,
        )

    def uow_factory(self) -> FakeUnitOfWork:
        return self.uow


async def test_create_restaurant_trims_name_and_commits() -> None:
    env = Env()
    created = await CreateRestaurantUseCase(env.uow_factory).execute(name="  Sabor & Cia ")

    assert created.name == "Sabor & Cia"
    assert env.uow.committed
    found = await GetRestaurantUseCase(env.uow_factory).execute(restaurant_id=created.id)
    assert found == created


async def test_create_restaurant_with_invalid_name_persists_nothing() -> None:
    env = Env()
    with pytest.raises(EmptyFieldError):
        await CreateRestaurantUseCase(env.uow_factory).execute(name=" \t\n ")
    assert not env.uow.committed


async def test_missing_restaurant_is_reported_by_every_reader() -> None:
    env = Env()
    missing = uuid4()
    with pytest.raises(RestaurantNotFoundError):
        await GetRestaurantUseCase(env.uow_factory).execute(restaurant_id=missing)
    with pytest.raises(RestaurantNotFoundError):
        await GetImportJobUseCase(env.uow_factory).execute(restaurant_id=missing, job_id=uuid4())
    with pytest.raises(RestaurantNotFoundError):
        await ListReviewsUseCase(env.uow_factory, CONFIG).execute(
            restaurant_id=missing, limit=10, offset=0
        )


async def test_import_job_is_visible_only_to_its_restaurant() -> None:
    env = Env()
    job = await env.jobs.create(ImportJob(restaurant_id=env.mine.id))
    use_case = GetImportJobUseCase(env.uow_factory)

    assert await use_case.execute(restaurant_id=env.mine.id, job_id=job.id) == job
    with pytest.raises(ImportJobNotFoundError):
        await use_case.execute(restaurant_id=env.other.id, job_id=job.id)
    with pytest.raises(ImportJobNotFoundError):
        await use_case.execute(restaurant_id=env.mine.id, job_id=uuid4())


async def test_list_reviews_returns_page_and_total() -> None:
    env = Env()
    await env.reviews.insert_many_if_not_exists(
        [
            Review(
                restaurant_id=env.mine.id,
                source_system="google",
                external_id=str(day),
                rating=4,
                content="ok",
                reviewed_at=datetime(2026, 1, day, tzinfo=UTC),
            )
            for day in (1, 2, 3)
        ]
    )
    page = await ListReviewsUseCase(env.uow_factory, CONFIG).execute(
        restaurant_id=env.mine.id, limit=2, offset=1
    )
    assert [i.review.external_id for i in page.items] == ["2", "1"]
    assert (page.total, page.limit, page.offset) == (3, 2, 1)


@pytest.mark.parametrize(("limit", "offset"), [(0, 0), (MAX_PAGE_SIZE + 1, 0), (1, -1)])
async def test_list_reviews_rejects_invalid_paging(limit: int, offset: int) -> None:
    env = Env()
    with pytest.raises(ValueError, match="must"):
        await ListReviewsUseCase(env.uow_factory, CONFIG).execute(
            restaurant_id=env.mine.id, limit=limit, offset=offset
        )
