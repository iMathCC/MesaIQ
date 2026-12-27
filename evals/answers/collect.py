"""Ask the real Gemini the questions of the evaluation and save what happened to each.

    MESAIQ_TEST_DATABASE_URL=... uv run python -m evals.answers.collect --max-calls 80

``--max-calls`` limits the whole file, including earlier runs. A question with an outcome,
even a failure, is never asked again: run the same command to continue. Only questions
interrupted by a refusal of the provider (quota, key) or by a crash are asked again, and
the interruption stays in the file. Uses fictional data, on ``mesaiq_test`` only.
"""

import argparse
import asyncio
import os
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evals.answers.dataset import store_dataset
from evals.answers.records import (
    CALLS_PER_QUESTION,
    QUESTIONS_PATH,
    RUNS_PATH,
    SMOKE_QUESTIONS_PATH,
    SMOKE_RUNS_PATH,
    AnswerQuestion,
    CitedMetric,
    Outcome,
    Run,
    RunClaim,
    append_run,
    calls_used,
    final_runs,
    load_runs,
)
from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.answers import (
    Answer,
    DraftedAnswer,
    Evidence,
    TokenUsage,
    ToolSelection,
)
from mesaiq.application.ports.answer_provider import AnswerProvider
from mesaiq.application.ports.llm_provider import LLMInvalidResponseError, LLMProviderError
from mesaiq.application.use_cases.answer_question import (
    ANSWER_TIMEOUT_SECONDS,
    AnswerQuestionUseCase,
)
from mesaiq.config import get_settings
from mesaiq.infrastructure.ai.gemini_adapter import (
    ANSWER_PROMPT_VERSION,
    PROVIDER_NAME,
    GeminiAnswerAdapter,
)
from mesaiq.infrastructure.ai.local_embedding_adapter import LocalEmbeddingAdapter
from mesaiq.infrastructure.database.models import Restaurant as RestaurantModel
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork

DEFAULT_PAUSE_SECONDS = 8.0
MAX_CONSECUTIVE_FAILURES = 3


class CollectionStopped(Exception):
    """The next calls would fail for the same reason, or are over the limit."""


class ObservedProvider:
    """Count the calls when they start, and keep what the use case does not return."""

    def __init__(self, provider: AnswerProvider) -> None:
        self._provider = provider
        self.reset()

    def reset(self) -> None:
        self.calls = 0
        self.usage = TokenUsage()
        self.tools: list[str] = []
        self.drafted = False
        self.written: list[str] = []

    async def choose_tools(self, question: str, today: date) -> ToolSelection:
        self.calls += 1
        selection = await self._provider.choose_tools(question, today)
        self.usage += selection.usage
        self.tools = [call.name for call in selection.calls]
        return selection

    async def write_answer(self, question: str, evidence: Evidence) -> DraftedAnswer:
        self.calls += 1
        answer = await self._provider.write_answer(question, evidence)
        self.usage += answer.usage
        self.drafted = True
        self.written = [claim.text for claim in answer.draft.claims]
        return answer


Ask = Callable[[AnswerQuestion], Awaitable[Answer]]


def _is_shared_refusal(exc: LLMProviderError) -> bool:
    """HTTP 4xx other than a timeout, or another model answering: any call would fail."""
    if isinstance(exc, LLMInvalidResponseError):
        return False
    if exc.__cause__ is None:
        return "instead of the configured" in str(exc)
    code = getattr(exc.__cause__, "code", None)
    return isinstance(code, int) and 400 <= code < 500 and code != 408


def _claims(answer: Answer) -> list[RunClaim]:
    return [
        RunClaim(
            text=claim.text,
            reviews=[review.external_id for review in claim.reviews],
            metrics=[
                CitedMetric(
                    id=metric.id,
                    label=metric.label,
                    value=metric.value,
                    unit=metric.unit.value,
                    reviews_counted=metric.reviews_counted,
                    start_date=metric.period.start,
                    end_date=metric.period.end,
                )
                for metric in claim.metrics
            ],
        )
        for claim in answer.claims
    ]


async def ask_and_record(
    question: AnswerQuestion, ask: Ask, observed: ObservedProvider, path: Path, model_name: str
) -> Run:
    """Record the start, ask, and record the outcome, whatever it is."""

    def record(outcome: Outcome, error: str | None = None, answer: Answer | None = None) -> Run:
        run = Run(
            question_id=question.id,
            model_name=model_name,
            prompt_version=ANSWER_PROMPT_VERSION,
            collected_at=datetime.now(UTC).isoformat(timespec="seconds"),
            outcome=outcome,
            calls=observed.calls,
            error=error,
            drafted=observed.drafted,
            tools=observed.tools,
            input_tokens=observed.usage.input_tokens,
            output_tokens=observed.usage.output_tokens,
            latency_seconds=round(time.monotonic() - start, 2),
            claims=_claims(answer) if answer else [],
            refused_claims=observed.written if outcome == Outcome.REFUSED else [],
        )
        append_run(path, run)
        return run

    observed.reset()
    start = time.monotonic()
    record(Outcome.STARTED)
    try:
        answer = await ask(question)
    except LLMInvalidResponseError as exc:
        observed.usage += exc.usage
        return record(Outcome.REFUSED, getattr(exc, "code", None) or str(exc))
    except LLMProviderError as exc:
        observed.usage += exc.usage
        shared = _is_shared_refusal(exc)
        return record(Outcome.INTERRUPTED if shared else Outcome.FAILED, str(exc))
    except Exception as exc:
        return record(Outcome.FAILED, type(exc).__name__)
    return record(Outcome(answer.status.value), answer=answer)


async def collect(
    *,
    questions: Sequence[AnswerQuestion],
    ask: Ask,
    observed: ObservedProvider,
    path: Path,
    model_name: str,
    max_calls: int,
    pause_seconds: float,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> int:
    """Ask the questions without an outcome, one at a time. Return how many were asked.

    Raises:
        CollectionStopped: the limit, a refusal of the provider or repeated failures.
    """
    runs = load_runs(path)
    if any((r.model_name, r.prompt_version) != (model_name, ANSWER_PROMPT_VERSION) for r in runs):
        raise CollectionStopped("o arquivo tem respostas de outro modelo ou prompt")
    done = final_runs(runs)
    failures = asked = 0
    for question in questions:
        if question.id in done:
            continue
        used = calls_used(load_runs(path))
        if used + CALLS_PER_QUESTION > max_calls:
            raise CollectionStopped(f"limite de chamadas: {used} usadas de {max_calls}")
        if asked:
            await sleep(pause_seconds)
        run = await ask_and_record(question, ask, observed, path, model_name)
        asked += 1
        print(f"{run.question_id}: {run.outcome} {run.error or ''} ({run.latency_seconds}s)")
        if run.outcome == Outcome.INTERRUPTED:
            raise CollectionStopped(run.error or "recusa do provedor")
        failures = failures + 1 if run.outcome == Outcome.FAILED else 0
        if failures == MAX_CONSECUTIVE_FAILURES:
            raise CollectionStopped(f"{failures} falhas seguidas; última: {run.error}")
    return asked


async def _run(url: str, smoke: bool, max_calls: int, pause_seconds: float) -> None:
    settings = get_settings()
    if settings.gemini_api_key is None or settings.analysis_provider_name != PROVIDER_NAME:
        raise CollectionStopped("o Gemini não está configurado (MESAIQ_GEMINI_API_KEY)")
    config = AnalysisConfig(
        settings.analysis_provider_name,
        settings.analysis_model_name,
        settings.analysis_prompt_version,
    )
    observed = ObservedProvider(
        GeminiAnswerAdapter(
            api_key=settings.gemini_api_key,
            model_name=config.model_name,
            request_timeout_seconds=ANSWER_TIMEOUT_SECONDS,
        )
    )
    engine = create_async_engine(url)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    embeddings = LocalEmbeddingAdapter()
    restaurants: dict[str, UUID] = {}

    def uow() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(factory)

    async def ask(question: AnswerQuestion) -> Answer:
        return await AnswerQuestionUseCase(uow, observed, embeddings, config).execute(
            restaurant_id=restaurants[question.restaurant], question=question.question
        )

    try:
        await store_dataset(uow, factory, embeddings, config, restaurants)
        await collect(
            questions=AnswerQuestion.load(SMOKE_QUESTIONS_PATH if smoke else QUESTIONS_PATH),
            ask=ask,
            observed=observed,
            path=SMOKE_RUNS_PATH if smoke else RUNS_PATH,
            model_name=config.model_name,
            max_calls=max_calls,
            pause_seconds=pause_seconds,
        )
    finally:
        embeddings.close()
        async with factory() as session:
            await session.execute(
                delete(RestaurantModel).where(RestaurantModel.id.in_(restaurants.values()))
            )
            await session.commit()
        await engine.dispose()


def main() -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description="Collect answers from the real Gemini model.")
    parser.add_argument("--max-calls", type=int, required=True, help="for the whole file")
    parser.add_argument("--smoke", action="store_true", help="only the 3 questions of the trial")
    parser.add_argument("--pause", type=float, default=DEFAULT_PAUSE_SECONDS, help="seconds")
    args = parser.parse_args()

    url = os.environ.get("MESAIQ_TEST_DATABASE_URL", "")
    try:
        allowed = make_url(url).database == "mesaiq_test"
    except ArgumentError:
        allowed = False
    if not allowed:
        print("MESAIQ_TEST_DATABASE_URL deve apontar para o banco mesaiq_test.", file=sys.stderr)
        return 1
    path = SMOKE_RUNS_PATH if args.smoke else RUNS_PATH
    try:
        asyncio.run(_run(url, args.smoke, args.max_calls, args.pause))
    except CollectionStopped as exc:
        print(f"Coleta interrompida: {exc}.", file=sys.stderr)
        return 1
    finally:
        runs = load_runs(path)
        print(f"{len(final_runs(runs))} perguntas com resultado, {calls_used(runs)} chamadas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
