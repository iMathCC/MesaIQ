"""Ask the real model to analyze the labeled reviews and save every answer.

    uv run python -m evals.collect --limit 3

Answered reviews are never asked again: run the same command to continue. The metrics
are computed from the saved file by ``evals.report``, which never calls the model.
"""

import argparse
import asyncio
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path

from evals.records import (
    Answer,
    LabeledReview,
    Outcome,
    append_answer,
    load_answers,
    load_labels,
    results_path,
)
from mesaiq.application.dtos.analysis import AnalysisConfig, AnalysisResult
from mesaiq.application.ports.llm_provider import (
    LLMInvalidResponseError,
    LLMProvider,
    LLMProviderError,
)
from mesaiq.application.services.analysis_text import verify_storable_text
from mesaiq.application.services.evidence_verifier import verify_evidence
from mesaiq.config import get_settings
from mesaiq.infrastructure.ai.gemini_adapter import PROVIDER_NAME, GeminiLLMAdapter

DEFAULT_PAUSE_SECONDS = 4.0
MAX_CONSECUTIVE_FAILURES = 3


class CollectionStopped(Exception):
    """The next calls would fail for the same reason."""


def _is_shared_refusal(exc: LLMProviderError) -> bool:
    """Tell a refusal of any call (quota, key, model) from a failure of this one.

    HTTP 4xx, or an answer from another model, which has no underlying exception.
    """
    if exc.__cause__ is None:
        return True
    code = getattr(exc.__cause__, "code", None)
    return isinstance(code, int) and 400 <= code < 500


def _count_rejected_evidence(result: AnalysisResult, content: str) -> int:
    rejected = 0
    for aspect in result.aspects:
        try:
            verify_evidence(result.model_copy(update={"aspects": [aspect]}), content)
        except LLMInvalidResponseError:
            rejected += 1
    return rejected


async def analyze(llm: LLMProvider, review: LabeledReview, config: AnalysisConfig) -> Answer:
    """Analyze one review with the checks the application makes before saving.

    Raises:
        CollectionStopped: the provider refused the call (quota, key, model). Nothing about
            the review was measured, so there is no answer to save. Other failures (server
            error, timeout, invalid answer) are saved, counted and not asked again.
    """
    collected_at = datetime.now(UTC).isoformat(timespec="seconds")
    start = time.monotonic()
    outcome, error, response, rejected = Outcome.COMPLETED, None, None, 0
    try:
        response = await llm.analyze_review(review.content)
    except LLMInvalidResponseError as exc:
        outcome, error = Outcome.FAILED, str(exc)
    except LLMProviderError as exc:
        if _is_shared_refusal(exc):
            raise CollectionStopped(str(exc)) from exc
        outcome, error = Outcome.FAILED, str(exc)
    latency = time.monotonic() - start

    if response is not None:
        rejected = _count_rejected_evidence(response, review.content)
        try:
            verify_storable_text(response)
            verify_evidence(response, review.content)
        except LLMInvalidResponseError as exc:
            outcome, error = Outcome.REJECTED, str(exc)

    return Answer(
        review_id=review.id,
        provider_name=config.provider_name,
        model_name=config.model_name,
        prompt_version=config.prompt_version,
        collected_at=collected_at,
        latency_seconds=round(latency, 3),
        outcome=outcome,
        error=error,
        evidence_total=len(response.aspects) if response else 0,
        evidence_rejected=rejected,
        response=response,
    )


async def collect(
    *,
    llm: LLMProvider,
    config: AnalysisConfig,
    reviews: list[LabeledReview],
    path: Path,
    limit: int | None,
    pause_seconds: float,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> int:
    """Analyze the reviews without a saved answer, one at a time. Return how many."""
    saved = load_answers(path)
    pending = [review for review in reviews if review.id not in saved][:limit]
    failures_in_a_row = 0
    for index, review in enumerate(pending):
        if index:
            await sleep(pause_seconds)
        answer = await analyze(llm, review, config)
        append_answer(path, answer)
        print(f"{review.id}: {answer.outcome} ({answer.latency_seconds:.1f}s)", flush=True)
        failures_in_a_row = failures_in_a_row + 1 if answer.outcome == Outcome.FAILED else 0
        if failures_in_a_row == MAX_CONSECUTIVE_FAILURES:
            raise CollectionStopped(f"{failures_in_a_row} falhas seguidas; última: {answer.error}")
    return len(pending)


def main() -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description="Collect answers from the real Gemini model.")
    parser.add_argument("--limit", type=int, help="maximum number of new calls")
    parser.add_argument("--pause", type=float, default=DEFAULT_PAUSE_SECONDS, help="seconds")
    args = parser.parse_args()

    settings = get_settings()
    if settings.gemini_api_key is None or settings.analysis_provider_name != PROVIDER_NAME:
        print("O Gemini não está configurado (MESAIQ_GEMINI_API_KEY).", file=sys.stderr)
        return 1
    config = AnalysisConfig(
        provider_name=settings.analysis_provider_name,
        model_name=settings.analysis_model_name,
        prompt_version=settings.analysis_prompt_version,
    )
    path = results_path(config.model_name, config.prompt_version)
    reviews = load_labels()
    try:
        asyncio.run(
            collect(
                llm=GeminiLLMAdapter(
                    api_key=settings.gemini_api_key,
                    model_name=config.model_name,
                    request_timeout_seconds=settings.llm_request_timeout_seconds,
                ),
                config=config,
                reviews=reviews,
                path=path,
                limit=args.limit,
                pause_seconds=args.pause,
            )
        )
    except CollectionStopped as exc:
        reason = "Cota do Gemini esgotada" if "HTTP 429" in str(exc) else "Coleta interrompida"
        print(
            f"{reason}: {exc}\n{len(load_answers(path))} de {len(reviews)} respostas salvas. "
            "Não houve nova tentativa. Para continuar, rode o mesmo comando mais tarde.",
            file=sys.stderr,
        )
        return 2
    print(f"{len(load_answers(path))} de {len(reviews)} respostas salvas em {path.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
