"""Read API tests against the real, isolated PostgreSQL database (mesaiq_test)."""

import os
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete, event, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mesaiq.application.dtos.analysis import AnalysisConfig, AnalysisResult, AspectResult
from mesaiq.config import Settings
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.entities.review import Review
from mesaiq.domain.enums import AspectCategory, Sentiment
from mesaiq.infrastructure.database.models import Restaurant as RestaurantModel
from mesaiq.infrastructure.database.models import Review as ReviewModel
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from mesaiq.main import create_app
from tests.database_guard import validate_test_database_url

pytestmark = pytest.mark.integration

BASE = "/api/v1/restaurants"
ACTIVE = AnalysisConfig("gemini", "active-model", "v1")


class Database:
    """Seeds data through the real repositories and remembers what to delete."""

    def __init__(self, url: str, factory: async_sessionmaker[AsyncSession]) -> None:
        self.url = url
        self.factory = factory
        self.restaurant_ids: list[UUID] = []

    async def restaurant(self) -> UUID:
        restaurant = Restaurant(name="Leitura")
        self.restaurant_ids.append(restaurant.id)
        async with SqlAlchemyUnitOfWork(self.factory) as uow:
            await uow.restaurants.create(restaurant)
            await uow.commit()
        return restaurant.id

    async def reviews(self, restaurant_id: UUID, days: list[int]) -> list[Review]:
        reviews = [
            Review(
                restaurant_id=restaurant_id,
                source_system="google",
                external_id=f"r{index}",
                rating=4,
                content=f"Avaliação {index}",
                reviewed_at=datetime(2026, 1, day, tzinfo=UTC),
            )
            for index, day in enumerate(days)
        ]
        async with SqlAlchemyUnitOfWork(self.factory) as uow:
            await uow.reviews.insert_many_if_not_exists(reviews)
            await uow.commit()
        return reviews

    async def analyze_next(
        self, restaurant_id: UUID, config: AnalysisConfig, summary: str | None
    ) -> UUID:
        """Analyze the oldest eligible review; ``summary=None`` records a failure."""
        attempt_id = uuid4()
        now = datetime.now(UTC)
        async with SqlAlchemyUnitOfWork(self.factory) as uow:
            reserved = await uow.analyses.reserve_next(
                restaurant_id=restaurant_id,
                config=config,
                max_attempts=1,
                attempt_id=attempt_id,
                now=now,
            )
            assert reserved is not None
            if summary is None:
                await uow.analyses.fail(
                    analysis_id=reserved.analysis_id,
                    attempt_id=attempt_id,
                    error_summary="Gemini API error (HTTP 429)",
                    finished_at=now,
                )
            else:
                result = AnalysisResult(
                    overall_sentiment=Sentiment.NEGATIVE,
                    summary=summary,
                    aspects=[
                        AspectResult(
                            category=AspectCategory.FOOD_QUALITY,
                            sentiment=Sentiment.POSITIVE,
                            evidence=f"{summary} comida",
                        ),
                        AspectResult(
                            category=AspectCategory.DELIVERY,
                            sentiment=Sentiment.NEGATIVE,
                            evidence=f"{summary} entrega",
                        ),
                    ],
                )
                await uow.analyses.complete(
                    analysis_id=reserved.analysis_id,
                    attempt_id=attempt_id,
                    result=result,
                    finished_at=now,
                )
            await uow.commit()
        return reserved.review_id


@pytest.fixture
async def db() -> AsyncIterator[Database]:
    url = validate_test_database_url(os.getenv("MESAIQ_TEST_DATABASE_URL"))
    engine = create_async_engine(url)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    database = Database(url, factory)
    try:
        yield database
    finally:
        async with factory() as session:
            await session.execute(
                delete(RestaurantModel).where(RestaurantModel.id.in_(database.restaurant_ids))
            )
            await session.commit()
        await engine.dispose()


@pytest.fixture
def client(db: Database) -> Iterator[TestClient]:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        environment="test",
        database_url=SecretStr(db.url),
        gemini_api_key=SecretStr("fake-key"),
        analysis_model_name=ACTIVE.model_name,
        analysis_prompt_version=ACTIVE.prompt_version,
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@contextmanager
def _count_queries(client: TestClient) -> Iterator[list[str]]:
    app = client.app
    assert isinstance(app, FastAPI)
    engine = app.state.db_engine.sync_engine
    statements: list[str] = []

    def record(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


async def test_create_restaurant_then_read_it(client: TestClient, db: Database) -> None:
    created = client.post(BASE, json={"name": " Cantina é ótima "})
    assert created.status_code == 201
    restaurant_id = created.json()["id"]
    db.restaurant_ids.append(UUID(restaurant_id))

    found = client.get(f"{BASE}/{restaurant_id}")
    assert found.status_code == 200
    assert found.json()["name"] == "Cantina é ótima"
    assert datetime.fromisoformat(found.json()["created_at"]) == datetime.fromisoformat(
        created.json()["created_at"]
    )


async def test_unknown_restaurant_is_404_on_every_route(client: TestClient) -> None:
    missing = f"{BASE}/{uuid4()}"
    csv = {"file": ("r.csv", b"source_system,external_id,rating,content,reviewed_at\n", "text/csv")}
    responses = [
        client.get(missing),
        client.get(f"{missing}/reviews"),
        client.get(f"{missing}/reviews/imports/{uuid4()}"),
        client.post(f"{missing}/reviews/imports", files=csv),
        client.post(f"{missing}/analyses/process"),
    ]
    assert [r.status_code for r in responses] == [404] * 5


async def test_import_job_is_isolated_by_restaurant(client: TestClient, db: Database) -> None:
    mine, other = await db.restaurant(), await db.restaurant()
    csv = (
        b"source_system,external_id,rating,content,reviewed_at\n"
        b"google,a,5,Boa,2026-01-01\n"
        b"google,b,nove,Ruim,2026-01-01\n"
    )
    imported = client.post(
        f"{BASE}/{mine}/reviews/imports", files={"file": ("r.csv", csv, "text/csv")}
    ).json()
    job_id = imported["import_job_id"]

    found = client.get(f"{BASE}/{mine}/reviews/imports/{job_id}")
    assert found.status_code == 200
    body = found.json()
    assert (body["id"], body["restaurant_id"], body["status"]) == (job_id, str(mine), "COMPLETED")
    assert (body["rows_total"], body["rows_imported"], body["rows_rejected"]) == (2, 1, 1)
    assert body["finished_at"] is not None

    assert client.get(f"{BASE}/{other}/reviews/imports/{job_id}").status_code == 404
    assert client.get(f"{BASE}/{mine}/reviews/imports/{uuid4()}").status_code == 404


async def test_reviews_are_isolated_by_restaurant(client: TestClient, db: Database) -> None:
    mine, other, empty = await db.restaurant(), await db.restaurant(), await db.restaurant()
    my_reviews = await db.reviews(mine, [1])
    await db.reviews(other, [1, 2])

    body = client.get(f"{BASE}/{mine}/reviews").json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [str(my_reviews[0].id)]
    assert client.get(f"{BASE}/{empty}/reviews").json() == {
        "items": [],
        "total": 0,
        "limit": 20,
        "offset": 0,
    }


async def test_pages_are_stable_even_with_equal_dates(client: TestClient, db: Database) -> None:
    restaurant_id = await db.restaurant()
    reviews = await db.reviews(restaurant_id, [5, 5, 5, 5, 1, 9, 5])
    expected = [
        str(r.id) for r in sorted(reviews, key=lambda r: (r.reviewed_at, r.id), reverse=True)
    ]

    seen: list[str] = []
    for offset in range(0, 8, 2):
        body = client.get(f"{BASE}/{restaurant_id}/reviews?limit=2&offset={offset}").json()
        assert (body["total"], body["limit"], body["offset"]) == (7, 2, offset)
        seen += [item["id"] for item in body["items"]]
    assert seen == expected

    beyond = client.get(f"{BASE}/{restaurant_id}/reviews?offset=2147483647")
    assert beyond.status_code == 200
    assert (beyond.json()["items"], beyond.json()["total"]) == ([], 7)


async def test_only_the_analysis_of_the_active_configuration_is_listed(
    client: TestClient, db: Database
) -> None:
    restaurant_id = await db.restaurant()
    oldest, middle, newest = await db.reviews(restaurant_id, [1, 2, 3])
    # The oldest review has analyses of four configurations; only one is active.
    await db.analyze_next(restaurant_id, AnalysisConfig("other", "active-model", "v1"), "provedor")
    await db.analyze_next(restaurant_id, AnalysisConfig("gemini", "other-model", "v1"), "modelo")
    await db.analyze_next(restaurant_id, AnalysisConfig("gemini", "active-model", "v0"), "prompt")
    assert await db.analyze_next(restaurant_id, ACTIVE, "ativa") == oldest.id
    assert await db.analyze_next(restaurant_id, ACTIVE, None) == middle.id

    items = client.get(f"{BASE}/{restaurant_id}/reviews").json()["items"]
    assert [item["id"] for item in items] == [str(newest.id), str(middle.id), str(oldest.id)]

    assert items[0]["analysis"] is None

    failed = items[1]["analysis"]
    assert (failed["status"], failed["overall_sentiment"]) == ("FAILED", None)
    assert failed["error_summary"] == "Gemini API error (HTTP 429)"
    assert failed["aspects"] == []

    analysis = items[2]["analysis"]
    assert (analysis["status"], analysis["model_name"]) == ("COMPLETED", "active-model")
    assert analysis["summary"] == "ativa"
    assert analysis["aspects"] == [
        {"category": "delivery", "sentiment": "negative", "evidence": "ativa entrega"},
        {"category": "food_quality", "sentiment": "positive", "evidence": "ativa comida"},
    ]


async def test_analysis_of_another_model_alone_is_listed_as_null(
    client: TestClient, db: Database
) -> None:
    restaurant_id = await db.restaurant()
    await db.reviews(restaurant_id, [1])
    await db.analyze_next(restaurant_id, AnalysisConfig("gemini", "other-model", "v1"), "outro")

    items = client.get(f"{BASE}/{restaurant_id}/reviews").json()["items"]
    assert len(items) == 1
    assert items[0]["analysis"] is None


async def test_number_of_queries_does_not_grow_with_the_page(
    client: TestClient, db: Database
) -> None:
    restaurant_id = await db.restaurant()
    await db.reviews(restaurant_id, list(range(1, 11)))
    for index in range(10):
        await db.analyze_next(restaurant_id, ACTIVE, f"a{index}")

    counts = []
    for limit in (1, 10):
        with _count_queries(client) as statements:
            body = client.get(f"{BASE}/{restaurant_id}/reviews?limit={limit}").json()
        assert len(body["items"]) == limit
        assert all(len(item["analysis"]["aspects"]) == 2 for item in body["items"])
        counts.append(len([s for s in statements if s.lstrip().upper().startswith("SELECT")]))
    assert counts[0] == counts[1] <= 5


CSV_HEADER = "source_system,external_id,rating,content,reviewed_at\n"


@pytest.mark.parametrize(
    ("bad_row", "field"),
    [
        ("goo\x00gle,bad,5,Texto,2026-01-01", "source_system"),
        ("google,b\x00ad,5,Texto,2026-01-01", "external_id"),
        ("google,bad,5,Tex\x00to,2026-01-01", "content"),
        ("google,bad,5,Texto,2026-01-01\x0010:00", "reviewed_at"),
        ("google,bad,5,Texto,0001-01-01", "reviewed_at"),
        ("google,bad,5,Texto,0001-01-01T14:00:00+14:00", "reviewed_at"),
        ("google,bad,5,Texto,9999-12-31T23:59:59.999999", "reviewed_at"),
        ("google,bad,5,Texto,0001-01-01T00:00:00+14:00", "reviewed_at"),
        ("google,bad,5,Texto,0001-01-01T00:00:00+00:01", "reviewed_at"),
        ("google,bad,5,Texto,9999-12-31T23:59:59-12:00", "reviewed_at"),
        ("google,bad,5,Texto,9999-12-31T23:59:59-00:01", "reviewed_at"),
    ],
)
async def test_row_that_cannot_be_stored_is_rejected_alone(
    client: TestClient, db: Database, bad_row: str, field: str
) -> None:
    restaurant_id = await db.restaurant()
    csv = (
        f"{CSV_HEADER}google,first,5,Boa,2026-01-01\n{bad_row}\ngoogle,last,4,Boa,2026-01-02\n"
    ).encode()

    response = client.post(
        f"{BASE}/{restaurant_id}/reviews/imports", files={"file": ("r.csv", csv, "text/csv")}
    )
    assert response.status_code == 201
    body = response.json()
    assert (body["status"], body["rows_total"]) == ("COMPLETED", 3)
    assert (body["rows_imported"], body["rows_rejected"]) == (2, 1)
    assert [(e["line"], e["field"]) for e in body["errors"]] == [(3, field)]

    items = client.get(f"{BASE}/{restaurant_id}/reviews").json()["items"]
    assert [item["external_id"] for item in items] == ["last", "first"]


async def test_dates_just_inside_the_limits_are_stored_as_finite(
    client: TestClient, db: Database
) -> None:
    restaurant_id = await db.restaurant()
    dates = {
        "min-utc": ("0001-01-01T00:00:00.000001+00:00", "0001-01-01T00:00:00.000001+00:00"),
        "min-east": ("0001-01-01T14:00:01+14:00", "0001-01-01T00:00:01+00:00"),
        "min-west": ("0001-01-01T00:00:00-12:00", "0001-01-01T12:00:00+00:00"),
        "max-utc": ("9999-12-31T23:59:59.999998+00:00", "9999-12-31T23:59:59.999998+00:00"),
        "max-west": ("9999-12-31T11:59:59-12:00", "9999-12-31T23:59:59+00:00"),
        "max-east": ("9999-12-31T23:59:59+14:00", "9999-12-31T09:59:59+00:00"),
    }
    rows = "".join(f"google,{key},5,Texto,{sent}\n" for key, (sent, _) in dates.items())
    body = client.post(
        f"{BASE}/{restaurant_id}/reviews/imports",
        files={"file": ("r.csv", (CSV_HEADER + rows).encode(), "text/csv")},
    ).json()
    assert (body["rows_imported"], body["errors"]) == (len(dates), [])

    items = client.get(f"{BASE}/{restaurant_id}/reviews").json()["items"]
    stored = {i["external_id"]: datetime.fromisoformat(i["reviewed_at"]) for i in items}
    assert stored == {key: datetime.fromisoformat(utc) for key, (_, utc) in dates.items()}

    # The driver reads "infinity" back as a normal date, so ask the database itself.
    async with db.factory() as session:
        stmt = select(func.bool_and(func.isfinite(ReviewModel.reviewed_at))).where(
            ReviewModel.restaurant_id == restaurant_id
        )
        assert (await session.execute(stmt)).scalar_one() is True


async def test_list_restaurants_has_a_stable_order(client: TestClient, db: Database) -> None:
    # Old dates put these first, whatever else is in the database. Three have the same date.
    dates = [datetime(1990, 1, day, tzinfo=UTC) for day in (2, 2, 2, 1, 3)]
    mine = [Restaurant(name=f"R{index}", created_at=day) for index, day in enumerate(dates)]
    db.restaurant_ids += [restaurant.id for restaurant in mine]
    async with SqlAlchemyUnitOfWork(db.factory) as uow:
        for restaurant in reversed(mine):
            await uow.restaurants.create(restaurant)
        await uow.commit()
    expected = [str(r.id) for r in sorted(mine, key=lambda r: (r.created_at, r.id))]

    pages = [client.get(BASE, params={"limit": 2, "offset": at}).json() for at in (0, 2, 4)]
    assert [item["id"] for page in pages for item in page["items"]][:5] == expected
    assert [(page["limit"], page["offset"]) for page in pages] == [(2, 0), (2, 2), (2, 4)]
    assert pages[0]["items"][0] == client.get(f"{BASE}/{expected[0]}").json()

    total = pages[0]["total"]
    assert total >= 5
    # A new restaurant goes to the end: earlier pages stay the same.
    created = client.post(BASE, json={"name": "Novo"}).json()
    db.restaurant_ids.append(UUID(created["id"]))
    assert client.get(BASE, params={"limit": 2}).json() == pages[0] | {"total": total + 1}
    last = client.get(BASE, params={"offset": total}).json()
    assert [item["id"] for item in last["items"]] == [created["id"]]
    assert client.get(BASE, params={"offset": total + 1}).json()["items"] == []


@pytest.mark.parametrize(
    "query", ["limit=0", "limit=101", "limit=x", "offset=-1", "offset=9999999999999999999999"]
)
def test_list_restaurants_validates_paging(client: TestClient, query: str) -> None:
    assert client.get(f"{BASE}?{query}").status_code == 422
    assert client.get(BASE).json()["limit"] == 20
