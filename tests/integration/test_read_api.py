"""API tests for restaurant, review and import job routes (no real database)."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from mesaiq.api.dependencies import get_uow_factory
from mesaiq.config import Settings
from mesaiq.main import create_app
from tests.unit.test_use_case_import_reviews import (
    FakeImportJobRepository,
    FakeRestaurantRepository,
    FakeReviewRepository,
    FakeUnitOfWork,
)

BASE = "/api/v1/restaurants"


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    uow = FakeUnitOfWork(
        FakeRestaurantRepository({}), FakeReviewRepository(), FakeImportJobRepository()
    )
    app = create_app(settings)
    app.dependency_overrides[get_uow_factory] = lambda: lambda: uow
    with TestClient(app) as test_client:
        yield test_client


def test_create_and_get_restaurant(client: TestClient) -> None:
    created = client.post(BASE, json={"name": "  Cantina  "})
    assert created.status_code == 201
    body = created.json()
    assert set(body) == {"id", "name", "created_at"}
    assert body["name"] == "Cantina"

    found = client.get(f"{BASE}/{body['id']}")
    assert found.status_code == 200
    assert found.json() == body


@pytest.mark.parametrize(
    "content",
    [
        '{"name": ""}',
        '{"name": " \\t\\n "}',
        '{"name": "' + "a" * 256 + '"}',
        '{"name": "a\\u0000b"}',
        '{"name": "a\\ud800b"}',
        '{"name": NaN}',
        '{"name": ["\\ud800"]}',
        '{"nome": "\\ud800"}',
        '{"name": null}',
        '{"name": 5}',
        "{}",
    ],
)
def test_invalid_names_are_rejected(client: TestClient, content: str) -> None:
    response = client.post(BASE, content=content, headers={"Content-Type": "application/json"})
    assert response.status_code == 422


def test_name_with_255_characters_is_accepted(client: TestClient) -> None:
    assert client.post(BASE, json={"name": f" {'é' * 255} "}).status_code == 201


@pytest.mark.parametrize("path", ["", "/reviews", f"/reviews/imports/{uuid4()}"])
def test_unknown_restaurant_returns_404(client: TestClient, path: str) -> None:
    missing = uuid4()
    response = client.get(f"{BASE}/{missing}{path}")
    assert response.status_code == 404
    assert response.json() == {"detail": f"Restaurant with ID '{missing}' was not found."}


@pytest.mark.parametrize(
    "query", ["limit=0", "limit=101", "limit=x", "offset=-1", "offset=99999999999999999999"]
)
def test_invalid_paging_is_rejected(client: TestClient, query: str) -> None:
    restaurant_id = client.post(BASE, json={"name": "Cantina"}).json()["id"]
    assert client.get(f"{BASE}/{restaurant_id}/reviews?{query}").status_code == 422
