"""API tests for the analysis trigger endpoint (no real LLM, no real database)."""

from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import SecretStr

from mesaiq.api.dependencies import get_process_pending_reviews_use_case
from mesaiq.application.dtos.analysis import AnalysisConfig, AnalysisResult
from mesaiq.application.use_cases.process_pending_reviews import ProcessPendingReviewsUseCase
from mesaiq.config import Settings
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.entities.review import Review
from mesaiq.domain.enums import Sentiment
from mesaiq.main import create_app
from tests.fakes import FakeAnalysisRepository
from tests.unit.test_use_case_import_reviews import (
    FakeImportJobRepository,
    FakeRestaurantRepository,
    FakeReviewRepository,
    FakeUnitOfWork,
)


class StubLLM:
    async def analyze_review(self, content: str) -> AnalysisResult:
        return AnalysisResult(overall_sentiment=Sentiment.NEUTRAL, summary="ok", aspects=[])


def test_returns_503_when_llm_is_not_configured(settings: Settings) -> None:
    with TestClient(create_app(settings)) as client:
        response = client.post(f"/api/v1/restaurants/{uuid4()}/analyses/process")

    assert response.status_code == 503
    assert response.json() == {"detail": "LLM provider is not configured."}


def test_processes_pending_reviews_through_the_use_case(settings: Settings) -> None:
    rest_id = uuid4()
    repo = FakeAnalysisRepository(
        [
            Review(
                restaurant_id=rest_id,
                source_system="google",
                external_id="a1",
                rating=3,
                content="Mais ou menos",
                reviewed_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        ]
    )
    use_case = ProcessPendingReviewsUseCase(
        uow_factory=lambda: FakeUnitOfWork(
            FakeRestaurantRepository({rest_id: Restaurant(id=rest_id, name="Cantina")}),
            FakeReviewRepository(),
            FakeImportJobRepository(),
            analyses_repo=repo,
        ),
        llm=StubLLM(),
        config=AnalysisConfig("gemini", "m1", "v1"),
        max_attempts=3,
        processing_timeout_seconds=300,
    )
    app = create_app(settings.model_copy(update={"gemini_api_key": SecretStr("k")}))
    app.dependency_overrides[get_process_pending_reviews_use_case] = lambda: use_case

    with TestClient(app) as client:
        response = client.post(f"/api/v1/restaurants/{rest_id}/analyses/process?limit=5")
        too_big = client.post(f"/api/v1/restaurants/{rest_id}/analyses/process?limit=1000")

    assert response.status_code == 200
    assert response.json() == {
        "recovered_stale": 0,
        "reserved": 1,
        "completed": 1,
        "failed": 0,
        "discarded": 0,
        "released": 0,
        "stop_reason": None,
    }
    assert too_big.status_code == 422


def test_unknown_restaurant_returns_404_before_any_work(settings: Settings) -> None:
    use_case = ProcessPendingReviewsUseCase(
        uow_factory=lambda: FakeUnitOfWork(
            FakeRestaurantRepository({}), FakeReviewRepository(), FakeImportJobRepository()
        ),
        llm=StubLLM(),
        config=AnalysisConfig("gemini", "m1", "v1"),
        max_attempts=3,
        processing_timeout_seconds=300,
    )
    app = create_app(settings)
    app.dependency_overrides[get_process_pending_reviews_use_case] = lambda: use_case
    missing_id = uuid4()

    with TestClient(app) as client:
        response = client.post(f"/api/v1/restaurants/{missing_id}/analyses/process")

    assert response.status_code == 404
    assert response.json() == {"detail": f"Restaurant with ID '{missing_id}' was not found."}
