"""Validation and errors of the search routes (no real database, no model)."""

import logging
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from mesaiq.api.dependencies import get_embedding_provider, get_uow_factory
from mesaiq.application.ports.embedding_provider import EmbeddingProviderError
from mesaiq.application.use_cases.generate_embeddings import GenerateEmbeddingsUseCase
from mesaiq.application.use_cases.search_reviews import SearchReviewsUseCase
from mesaiq.config import Settings
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.main import create_app
from tests.embedding_fakes import FakeEmbeddingProvider
from tests.unit.test_use_case_import_reviews import (
    FakeImportJobRepository,
    FakeRestaurantRepository,
    FakeReviewRepository,
    FakeUnitOfWork,
)

RESTAURANT = Restaurant(name="Busca")
BASE = f"/api/v1/restaurants/{RESTAURANT.id}"


class BrokenProvider(FakeEmbeddingProvider):
    async def embed_question(self, text: str) -> list[float]:
        raise EmbeddingProviderError("The embedding model failed: OSError")


def _uow() -> FakeUnitOfWork:
    return FakeUnitOfWork(
        FakeRestaurantRepository({RESTAURANT.id: RESTAURANT}),
        FakeReviewRepository(),
        FakeImportJobRepository(),
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    app.dependency_overrides[get_uow_factory] = lambda: _uow
    app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"question": ""},
        {"question": " \n "},
        {"question": "a" * 501},
        {"question": "segredo\x00"},
        {"question": "segredo", "limit": 0},
        {"question": "segredo", "limit": 21},
        {"question": "segredo", "limit": "muitos"},
    ],
)
def test_invalid_searches_are_rejected(client: TestClient, payload: dict[str, Any]) -> None:
    response = client.post(f"{BASE}/reviews/search", json=payload)
    assert response.status_code == 422
    assert "segredo" not in response.text


def test_search_accepts_the_limits(client: TestClient) -> None:
    for payload in ({"question": "a" * 500, "limit": 20}, {"question": "a", "limit": 1}):
        response = client.post(f"{BASE}/reviews/search", json=payload)
        assert (response.status_code, response.json()) == (200, {"items": [], "pending": 0})


@pytest.mark.parametrize(("limit", "status"), [(0, 422), (501, 422), (1, 200), (500, 200)])
def test_generation_limit(client: TestClient, limit: int, status: int) -> None:
    response = client.post(f"{BASE}/embeddings/generate", params={"limit": limit})
    assert response.status_code == status


def test_unknown_restaurant(client: TestClient) -> None:
    base = f"/api/v1/restaurants/{uuid4()}"
    assert client.post(f"{base}/embeddings/generate").status_code == 404
    assert client.post(f"{base}/reviews/search", json={"question": "a"}).status_code == 404


def test_model_failure_answers_503(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    client.app.dependency_overrides[get_embedding_provider] = BrokenProvider  # type: ignore[attr-defined]
    response = client.post(f"{BASE}/reviews/search", json={"question": "segredo"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Embedding model unavailable."}
    assert "segredo" not in caplog.text


async def test_use_cases_refuse_invalid_limits() -> None:
    provider = FakeEmbeddingProvider()
    for limit in (0, 21):
        with pytest.raises(ValueError, match="limit"):
            await SearchReviewsUseCase(_uow, provider).execute(
                restaurant_id=RESTAURANT.id, question="a", limit=limit
            )
    for limit in (0, 501):
        with pytest.raises(ValueError, match="limit"):
            await GenerateEmbeddingsUseCase(_uow, provider).execute(
                restaurant_id=RESTAURANT.id, limit=limit
            )
