"""Measure the whole answer, with the check on, against the real Gemini.

    uv run python -m evals.support.usage --max-calls 45

Asks the 10 fixed questions once each, on the ``mesaiq_demo`` database only, and saves the
time, what was removed and which answers were not checked. It does not change the decision,
which comes from the test set. A question already in the file is not asked again.
"""

import argparse
import asyncio
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evals.answers.collect import DEFAULT_PAUSE_SECONDS, ObservedProvider
from evals.answers.records import JsonRecord
from evals.demo import DEMO_DATABASE, RESTAURANT_IDS, demo_config, demo_url
from evals.support.records import SUPPORT_DIR, append_line
from mesaiq.application.dtos.answers import Answer, Claim
from mesaiq.application.dtos.support import CheckedSupport, Deviation
from mesaiq.application.ports.llm_provider import LLMProviderError, LLMRefusedError
from mesaiq.application.ports.support_provider import SupportProvider
from mesaiq.application.use_cases.answer_question import (
    ANSWER_TIMEOUT_SECONDS,
    AnswerQuestionUseCase,
)
from mesaiq.config import get_settings
from mesaiq.infrastructure.ai.gemini_adapter import GeminiAnswerAdapter, GeminiSupportAdapter
from mesaiq.infrastructure.ai.local_embedding_adapter import LocalEmbeddingAdapter
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork

QUESTIONS_PATH = SUPPORT_DIR / "usage_questions.jsonl"
RUNS_PATH = SUPPORT_DIR / "usage_runs.jsonl"
MAX_CALLS_PER_QUESTION = 6  # two for the answer and one for the check, each tried twice


class UsageQuestion(JsonRecord):
    """A question about one of the restaurants of the demonstration."""

    id: str
    restaurant: str
    question: str


class RemovedClaim(JsonRecord):
    """A statement that the check removed, with the sources it cited."""

    text: str
    deviation: Deviation
    sources: list[str]


class UsageRun(JsonRecord):
    """What happened to one question."""

    id: str
    model_name: str
    collected_at: str
    status: str  # answered, no_data or the error
    seconds: float
    answer_calls: int
    check_calls: int
    checked: bool | None  # None: there was nothing to check
    shown: list[str]
    removed: list[RemovedClaim]
    tokens: int


class ObservedSupport:
    """Keep what the check received and answered, which the use case does not return."""

    def __init__(self, provider: SupportProvider) -> None:
        self._provider = provider
        self.reset()

    def reset(self) -> None:
        self.calls = 0
        self.tokens = 0
        self.removed: list[RemovedClaim] = []

    async def check_support(self, claims: Sequence[Claim]) -> CheckedSupport:
        self.calls += 1
        checked = await self._provider.check_support(claims)
        self.tokens = checked.usage.input_tokens + checked.usage.output_tokens
        for verdict in checked.verdicts:
            if verdict.deviation and 1 <= verdict.claim <= len(claims):
                claim = claims[verdict.claim - 1]
                sources = [review.content for review in claim.reviews]
                sources += [f"{m.label}: {m.display_value}" for m in claim.metrics]
                removed = RemovedClaim(
                    text=claim.text, deviation=verdict.deviation, sources=sources
                )
                self.removed.append(removed)
        return checked


async def _run(max_calls: int, pause_seconds: float) -> None:
    settings = get_settings()
    if settings.gemini_api_key is None:
        raise SystemExit("o Gemini não está configurado (MESAIQ_GEMINI_API_KEY)")
    config = demo_config()
    provider = ObservedProvider(
        GeminiAnswerAdapter(
            api_key=settings.gemini_api_key,
            model_name=config.model_name,
            request_timeout_seconds=ANSWER_TIMEOUT_SECONDS,
        )
    )
    support = ObservedSupport(
        GeminiSupportAdapter(
            api_key=settings.gemini_api_key,
            model_name=config.model_name,
            request_timeout_seconds=ANSWER_TIMEOUT_SECONDS,
        )
    )
    engine = create_async_engine(demo_url(settings.database_url.get_secret_value(), DEMO_DATABASE))
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    embeddings = LocalEmbeddingAdapter()
    use_case = AnswerQuestionUseCase(
        lambda: SqlAlchemyUnitOfWork(sessions), provider, embeddings, config, support=support
    )
    done = UsageRun.load(RUNS_PATH) if RUNS_PATH.exists() else []
    calls = sum(run.answer_calls + run.check_calls for run in done)
    asked = {run.id for run in done}
    try:
        for question in UsageQuestion.load(QUESTIONS_PATH):
            if question.id in asked:
                continue
            if calls + MAX_CALLS_PER_QUESTION > max_calls:
                print(f"Limite de chamadas: {calls} usadas de {max_calls}.")
                return
            provider.reset()
            support.reset()
            answer: Answer | None = None
            refused = False
            start = time.monotonic()
            try:
                answer = await use_case.execute(
                    restaurant_id=RESTAURANT_IDS[question.restaurant], question=question.question
                )
                status = answer.status.value
            except LLMProviderError as exc:
                status, refused = str(exc), isinstance(exc, LLMRefusedError)
            seconds = time.monotonic() - start
            run = UsageRun(
                id=question.id,
                model_name=config.model_name,
                collected_at=datetime.now(UTC).isoformat(timespec="seconds"),
                status=status,
                seconds=round(seconds, 2),
                answer_calls=provider.calls,
                check_calls=support.calls,
                checked=not (answer and answer.support_check_failed) if support.calls else None,
                shown=[claim.text for claim in answer.claims] if answer else [],
                removed=support.removed,
                tokens=provider.usage.input_tokens + provider.usage.output_tokens + support.tokens,
            )
            append_line(RUNS_PATH, run)
            calls += run.answer_calls + run.check_calls
            print(f"{run.id}: {run.status} em {run.seconds} s, {len(run.removed)} retiradas")
            if refused:
                print("O provedor recusou por cota ou chave.")
                return
            await asyncio.sleep(pause_seconds)
    finally:
        embeddings.close()
        await engine.dispose()


def main() -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description="Measure complete answers with the real Gemini.")
    parser.add_argument("--max-calls", type=int, required=True, help="for the whole file")
    parser.add_argument("--pause", type=float, default=DEFAULT_PAUSE_SECONDS, help="seconds")
    args = parser.parse_args()
    asyncio.run(_run(args.max_calls, args.pause))
    return 0


if __name__ == "__main__":
    sys.exit(main())
