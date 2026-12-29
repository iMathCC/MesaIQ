"""Validation of the answers route (no database, no model)."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from mesaiq.api.dependencies import (
    get_answer_provider,
    get_embedding_provider,
    get_support_provider,
    get_uow_factory,
)
from mesaiq.config import Settings
from mesaiq.main import create_app
from tests.answer_fakes import ScriptedProvider
from tests.embedding_fakes import FakeEmbeddingProvider
from tests.integration.test_semantic_search_api import BASE, _uow

PROVIDER = ScriptedProvider([("search_reviews", {"query": "x"})])


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    app.dependency_overrides[get_uow_factory] = lambda: _uow
    app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider
    app.dependency_overrides[get_support_provider] = lambda: None  # it also needs the key
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize(
    "payload",
    [{}, {"question": " \n "}, {"question": "a" * 501}, {"question": "segredo\x00"}],
)
def test_invalid_questions(client: TestClient, payload: dict[str, Any]) -> None:
    client.app.dependency_overrides[get_answer_provider] = lambda: PROVIDER  # type: ignore[attr-defined]
    response = client.post(f"{BASE}/answers", json=payload)
    assert response.status_code == 422
    assert "segredo" not in response.text


def test_longest_question_without_reviews(client: TestClient) -> None:
    client.app.dependency_overrides[get_answer_provider] = lambda: PROVIDER  # type: ignore[attr-defined]
    response = client.post(f"{BASE}/answers", json={"question": "a" * 500})
    assert (response.status_code, response.json()["status"]) == (200, "no_data")


def test_without_a_key_it_answers_503(client: TestClient) -> None:
    del client.app.dependency_overrides[get_support_provider]  # type: ignore[attr-defined]
    response = client.post(f"{BASE}/answers", json={"question": "a"})
    assert response.status_code == 503
    assert response.json() == {"detail": "LLM provider is not configured."}
