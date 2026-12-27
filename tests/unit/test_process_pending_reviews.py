"""Unit tests for ProcessPendingReviewsUseCase and RecoverStaleAnalysesUseCase."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from mesaiq.application.dtos.analysis import AnalysisConfig, AnalysisResult, AspectResult
from mesaiq.application.ports.llm_provider import LLMInvalidResponseError, LLMProviderError
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.application.use_cases.process_pending_reviews import ProcessPendingReviewsUseCase
from mesaiq.application.use_cases.recover_stale_analyses import (
    STALE_ANALYSIS_ERROR_SUMMARY,
    RecoverStaleAnalysesUseCase,
)
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.entities.review import Review
from mesaiq.domain.enums import AnalysisStatus, AspectCategory, Sentiment
from tests.fakes import FakeAnalysisRepository
from tests.unit.test_use_case_import_reviews import (
    FakeImportJobRepository,
    FakeRestaurantRepository,
    FakeReviewRepository,
    FakeUnitOfWork,
)

CONFIG = AnalysisConfig(provider_name="gemini", model_name="m1", prompt_version="v1")
GOOD = AnalysisResult(
    overall_sentiment=Sentiment.POSITIVE,
    summary="Gostou.",
    aspects=[
        AspectResult(
            category=AspectCategory.FOOD_QUALITY, sentiment=Sentiment.POSITIVE, evidence="ótima"
        )
    ],
)


class FakeLLM:
    """Scripted LLM: each call pops the next outcome (result or exception)."""

    def __init__(self, outcomes: list[AnalysisResult | Exception]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[str] = []
        self.before_return: Callable[[], None] | None = None

    async def analyze_review(self, content: str) -> AnalysisResult:
        self.calls.append(content)
        if self.before_return:
            self.before_return()
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _review(restaurant_id, n: int) -> Review:  # type: ignore[no-untyped-def]
    return Review(
        restaurant_id=restaurant_id,
        source_system="google",
        external_id=f"r{n}",
        rating=5,
        content=f"comida ótima {n}",
        reviewed_at=datetime(2026, 1, n, tzinfo=UTC),
    )


def _build(
    outcomes: list[AnalysisResult | Exception], n_reviews: int = 2, max_attempts: int = 3
) -> tuple[ProcessPendingReviewsUseCase, FakeAnalysisRepository, FakeLLM, object]:
    restaurant_id = uuid4()
    repo = FakeAnalysisRepository([_review(restaurant_id, i + 1) for i in range(n_reviews)])
    llm = FakeLLM(outcomes)
    restaurant = Restaurant(id=restaurant_id, name="Cantina")
    use_case = ProcessPendingReviewsUseCase(
        uow_factory=lambda: FakeUnitOfWork(
            FakeRestaurantRepository({restaurant_id: restaurant}),
            FakeReviewRepository(),
            FakeImportJobRepository(),
            analyses_repo=repo,
        ),
        llm=llm,
        config=CONFIG,
        max_attempts=max_attempts,
        processing_timeout_seconds=300,
    )
    return use_case, repo, llm, restaurant_id


async def test_completes_pending_reviews_in_reviewed_at_order() -> None:
    use_case, repo, llm, rid = _build([GOOD, GOOD])
    result = await use_case.execute(restaurant_id=rid, limit=10)  # type: ignore[arg-type]

    assert (result.reserved, result.completed, result.failed) == (2, 2, 0)
    assert llm.calls == ["comida ótima 1", "comida ótima 2"]
    analysis = repo.analyses[(repo.reviews[0].id, "gemini", "m1", "v1")]
    assert analysis.status == AnalysisStatus.COMPLETED
    assert analysis.attempt_count == 1
    assert analysis.aspects[0].evidence == "ótima"


async def test_unknown_restaurant_changes_nothing() -> None:
    use_case, repo, llm, rid = _build([GOOD], n_reviews=1)
    await repo.reserve_next(
        restaurant_id=rid,  # type: ignore[arg-type]
        config=CONFIG,
        max_attempts=3,
        attempt_id=uuid4(),
        now=datetime.now(UTC) - timedelta(hours=1),
    )
    with pytest.raises(RestaurantNotFoundError):
        await use_case.execute(restaurant_id=uuid4(), limit=1)

    assert llm.calls == []
    assert next(iter(repo.analyses.values())).status == AnalysisStatus.PROCESSING


async def test_limit_caps_processing() -> None:
    use_case, _, llm, rid = _build([GOOD], n_reviews=3)
    result = await use_case.execute(restaurant_id=rid, limit=1)  # type: ignore[arg-type]
    assert result.reserved == 1
    assert len(llm.calls) == 1


async def test_provider_error_marks_failed_with_safe_summary_and_continues() -> None:
    use_case, repo, _, rid = _build([LLMProviderError("Gemini API error (HTTP 429)"), GOOD])
    result = await use_case.execute(restaurant_id=rid, limit=10)  # type: ignore[arg-type]

    assert (result.completed, result.failed) == (1, 1)
    failed = repo.analyses[(repo.reviews[0].id, "gemini", "m1", "v1")]
    assert failed.status == AnalysisStatus.FAILED
    assert failed.error_summary == "Gemini API error (HTTP 429)"
    assert failed.finished_at is not None


async def test_unexpected_error_is_reduced_to_class_name() -> None:
    use_case, repo, _, rid = _build([RuntimeError("secret-token content leak")], n_reviews=1)
    await use_case.execute(restaurant_id=rid, limit=1)  # type: ignore[arg-type]
    failed = next(iter(repo.analyses.values()))
    assert failed.error_summary == "Unexpected error: RuntimeError"
    assert "secret" not in (failed.error_summary or "")


def _with_evidence(*evidence: str) -> AnalysisResult:
    return AnalysisResult(
        overall_sentiment=Sentiment.POSITIVE,
        summary="Gostou.",
        aspects=[
            AspectResult(
                category=AspectCategory.FOOD_QUALITY, sentiment=Sentiment.POSITIVE, evidence=text
            )
            for text in evidence
        ],
    )


async def test_invented_evidence_fails_the_whole_analysis(
    caplog: pytest.LogCaptureFixture,
) -> None:
    invented = "sobremesa inesquecível"
    outcomes: list[AnalysisResult | Exception] = [_with_evidence("comida", invented, "ótima")]
    use_case, repo, _, rid = _build(outcomes, n_reviews=1)
    result = await use_case.execute(restaurant_id=rid, limit=1)  # type: ignore[arg-type]

    assert (result.completed, result.failed) == (0, 1)
    analysis = next(iter(repo.analyses.values()))
    assert analysis.status == AnalysisStatus.FAILED
    assert analysis.error_summary == "1 of 3 evidence excerpts not found in the review"
    assert (analysis.overall_sentiment, analysis.summary, analysis.aspects) == (None, None, [])
    assert "Analysis failed" in caplog.text
    assert invented not in caplog.text


async def test_invented_evidence_follows_the_attempt_limit() -> None:
    outcomes: list[AnalysisResult | Exception] = [_with_evidence("inventada")] * 5
    use_case, repo, llm, rid = _build(outcomes, n_reviews=1, max_attempts=2)
    for _ in range(4):
        await use_case.execute(restaurant_id=rid, limit=5)  # type: ignore[arg-type]

    assert next(iter(repo.analyses.values())).attempt_count == 2
    assert len(llm.calls) == 2


async def test_valid_analysis_after_invented_evidence_is_completed() -> None:
    use_case, repo, _, rid = _build([_with_evidence("inventada"), GOOD], n_reviews=1)
    await use_case.execute(restaurant_id=rid, limit=1)  # type: ignore[arg-type]
    await use_case.execute(restaurant_id=rid, limit=1)  # type: ignore[arg-type]

    analysis = next(iter(repo.analyses.values()))
    assert (analysis.status, analysis.error_summary) == (AnalysisStatus.COMPLETED, None)


async def test_failed_review_is_not_retried_within_the_same_run() -> None:
    use_case, _repo, llm, rid = _build([LLMProviderError("429")] * 3, n_reviews=1, max_attempts=3)
    result = await use_case.execute(restaurant_id=rid, limit=10)  # type: ignore[arg-type]
    assert (result.reserved, result.failed) == (1, 1)
    assert len(llm.calls) == 1


async def test_failed_review_is_retried_until_max_attempts() -> None:
    errors: list[AnalysisResult | Exception] = [LLMInvalidResponseError("bad")] * 5
    use_case, repo, llm, rid = _build(errors, n_reviews=1, max_attempts=2)

    for _ in range(4):
        await use_case.execute(restaurant_id=rid, limit=5)  # type: ignore[arg-type]

    analysis = next(iter(repo.analyses.values()))
    assert analysis.status == AnalysisStatus.FAILED
    assert analysis.attempt_count == 2
    assert len(llm.calls) == 2  # never retried beyond max_attempts


async def test_failed_then_retry_succeeds_and_clears_error() -> None:
    use_case, repo, _, rid = _build([LLMProviderError("boom"), GOOD], n_reviews=1)
    await use_case.execute(restaurant_id=rid, limit=1)  # type: ignore[arg-type]
    await use_case.execute(restaurant_id=rid, limit=1)  # type: ignore[arg-type]

    analysis = next(iter(repo.analyses.values()))
    assert analysis.status == AnalysisStatus.COMPLETED
    assert analysis.attempt_count == 2
    assert analysis.error_summary is None


async def test_late_result_from_stale_attempt_is_discarded() -> None:
    """A newer attempt takes over while the LLM call is in flight; the old result is fenced."""
    use_case, repo, llm, rid = _build([GOOD], n_reviews=1)

    def steal_reservation() -> None:
        analysis = next(iter(repo.analyses.values()))
        analysis.attempt_id = uuid4()  # another worker re-reserved with a new attempt_id
        analysis.attempt_count += 1

    llm.before_return = steal_reservation
    result = await use_case.execute(restaurant_id=rid, limit=1)  # type: ignore[arg-type]

    assert (result.completed, result.discarded) == (0, 1)
    analysis = next(iter(repo.analyses.values()))
    assert analysis.status == AnalysisStatus.PROCESSING
    assert analysis.summary is None
    assert analysis.aspects == []


async def test_other_configuration_does_not_block_active_one() -> None:
    use_case, repo, _, rid = _build([GOOD], n_reviews=1)
    old = AnalysisConfig(provider_name="gemini", model_name="old", prompt_version="v0")
    await repo.reserve_next(
        restaurant_id=rid,  # type: ignore[arg-type]
        config=old,
        max_attempts=3,
        attempt_id=uuid4(),
        now=datetime.now(UTC),
    )
    result = await use_case.execute(restaurant_id=rid, limit=1)  # type: ignore[arg-type]
    assert result.completed == 1
    assert len(repo.analyses) == 2


async def test_stale_processing_is_recovered_then_reprocessed() -> None:
    use_case, repo, _, rid = _build([GOOD], n_reviews=1)
    first = await repo.reserve_next(
        restaurant_id=rid,  # type: ignore[arg-type]
        config=CONFIG,
        max_attempts=3,
        attempt_id=uuid4(),
        now=datetime.now(UTC) - timedelta(hours=1),
    )
    assert first is not None

    result = await use_case.execute(restaurant_id=rid, limit=1)  # type: ignore[arg-type]

    assert result.recovered_stale == 1
    assert result.completed == 1
    analysis = next(iter(repo.analyses.values()))
    assert analysis.attempt_count == 2
    assert analysis.attempt_id != first.attempt_id


async def test_recover_stale_analyses_only_touches_old_processing() -> None:
    now = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
    rid = uuid4()
    repo = FakeAnalysisRepository([_review(rid, 1), _review(rid, 2)])
    old = await repo.reserve_next(
        restaurant_id=rid,
        config=CONFIG,
        max_attempts=3,
        attempt_id=uuid4(),
        now=now - timedelta(hours=1),
    )
    recent = await repo.reserve_next(
        restaurant_id=rid, config=CONFIG, max_attempts=3, attempt_id=uuid4(), now=now
    )
    assert old is not None and recent is not None

    recovery = RecoverStaleAnalysesUseCase(
        lambda: FakeUnitOfWork(
            FakeRestaurantRepository({}),
            FakeReviewRepository(),
            FakeImportJobRepository(),
            analyses_repo=repo,
        ),
        timeout_seconds=300,
    )

    assert await recovery.execute(now=now) == 1
    assert repo.by_id(old.analysis_id).status == AnalysisStatus.FAILED
    assert repo.by_id(old.analysis_id).error_summary == STALE_ANALYSIS_ERROR_SUMMARY
    assert repo.by_id(recent.analysis_id).status == AnalysisStatus.PROCESSING


def test_invalid_parameters_are_rejected() -> None:
    with pytest.raises(ValueError, match="positive"):
        RecoverStaleAnalysesUseCase(lambda: None, timeout_seconds=0)  # type: ignore[arg-type,return-value]
