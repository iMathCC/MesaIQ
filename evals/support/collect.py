"""Ask the real Gemini to check the statements of one set and save what happened.

    uv run python -m evals.support.collect --set dev --max-calls 10

One call checks a group of statements. ``--max-calls`` limits the whole file, including
earlier runs. A group with an outcome, even a failure, is never sent again: run the same
command to continue. Only groups interrupted by a refusal of the provider (quota, key) or by
a crash are sent again, and the interruption stays in the file. Uses no database.
"""

import argparse
import asyncio
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

from evals.answers.collect import (
    DEFAULT_PAUSE_SECONDS,
    MAX_CONSECUTIVE_FAILURES,
    CollectionStopped,
    _is_shared_refusal,
)
from evals.support.records import (
    Batch,
    CheckOutcome,
    CheckRun,
    SetName,
    append_line,
    check_calls,
    final_checks,
    load_batches,
    load_check_runs,
    runs_path,
)
from mesaiq.application.dtos.answers import TokenUsage
from mesaiq.application.dtos.support import ClaimVerdict
from mesaiq.application.ports.llm_provider import LLMProviderError
from mesaiq.application.ports.support_provider import SupportProvider
from mesaiq.application.services.support_checker import SupportCheckerService
from mesaiq.application.use_cases.answer_question import ANSWER_TIMEOUT_SECONDS
from mesaiq.config import get_settings
from mesaiq.infrastructure.ai.gemini_adapter import (
    PROVIDER_NAME,
    SUPPORT_PROMPT_VERSION,
    GeminiSupportAdapter,
)


async def check_and_record(
    batch: Batch, checker: SupportCheckerService, path: Path, model_name: str
) -> CheckRun:
    """Record the start, make one call, and record the outcome, whatever it is."""
    start = time.monotonic()

    def record(
        outcome: CheckOutcome,
        usage: TokenUsage | None = None,
        error: str | None = None,
        verdicts: Sequence[ClaimVerdict] = (),
    ) -> CheckRun:
        usage = usage or TokenUsage()
        run = CheckRun(
            batch=batch.id,
            fingerprint=batch.fingerprint,
            model_name=model_name,
            prompt_version=SUPPORT_PROMPT_VERSION,
            collected_at=datetime.now(UTC).isoformat(timespec="seconds"),
            outcome=outcome,
            error=error,
            verdicts=list(verdicts),
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            latency_seconds=round(time.monotonic() - start, 2),
        )
        append_line(path, run)
        return run

    record(CheckOutcome.STARTED)
    try:
        checked = await checker.check(batch.claims)
    except LLMProviderError as exc:
        shared = _is_shared_refusal(exc)
        outcome = CheckOutcome.INTERRUPTED if shared else CheckOutcome.FAILED
        return record(outcome, exc.usage, str(exc))
    except Exception as exc:
        return record(CheckOutcome.FAILED, error=type(exc).__name__)
    return record(CheckOutcome.CHECKED, checked.usage, verdicts=checked.verdicts)


async def collect(
    *,
    batches: Sequence[Batch],
    provider: SupportProvider,
    path: Path,
    model_name: str,
    max_calls: int,
    pause_seconds: float,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> int:
    """Check the groups without an outcome, one at a time. Return how many were sent.

    Raises:
        CollectionStopped: the limit, a refusal of the provider or repeated failures.
    """
    runs = load_check_runs(path)
    current = {batch.id: batch.fingerprint for batch in batches}
    if any(
        (run.model_name, run.fingerprint) != (model_name, current.get(run.batch)) for run in runs
    ):
        raise CollectionStopped("o arquivo tem resultados de outro modelo, prompt ou conjunto")
    done = final_checks(runs)
    checker = SupportCheckerService(provider)
    failures = sent = 0
    for batch in batches:
        if batch.id in done:
            continue
        used = check_calls(load_check_runs(path))
        if used >= max_calls:
            raise CollectionStopped(f"limite de chamadas: {used} usadas de {max_calls}")
        if sent:
            await sleep(pause_seconds)
        run = await check_and_record(batch, checker, path, model_name)
        sent += 1
        # Never the verdicts: the test set may still be waiting for its labels.
        print(f"{run.batch}: {run.outcome} {run.error or ''} ({run.latency_seconds}s)")
        if run.outcome == CheckOutcome.INTERRUPTED:
            raise CollectionStopped(run.error or "recusa do provedor")
        failures = failures + 1 if run.outcome == CheckOutcome.FAILED else 0
        if failures == MAX_CONSECUTIVE_FAILURES:
            raise CollectionStopped(f"{failures} falhas seguidas; última: {run.error}")
    return sent


async def _run(name: SetName, max_calls: int, pause_seconds: float) -> None:
    settings = get_settings()
    if settings.gemini_api_key is None or settings.analysis_provider_name != PROVIDER_NAME:
        raise CollectionStopped("o Gemini não está configurado (MESAIQ_GEMINI_API_KEY)")
    model_name = settings.support_model_name
    await collect(
        batches=load_batches(name),
        provider=GeminiSupportAdapter(
            api_key=settings.gemini_api_key,
            model_name=model_name,
            request_timeout_seconds=ANSWER_TIMEOUT_SECONDS,
        ),
        path=runs_path(name),
        model_name=model_name,
        max_calls=max_calls,
        pause_seconds=pause_seconds,
    )


def main() -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description="Check statements with the real Gemini model.")
    parser.add_argument("--set", choices=get_args(SetName), required=True, dest="name")
    parser.add_argument("--max-calls", type=int, required=True, help="for the whole file")
    parser.add_argument("--pause", type=float, default=DEFAULT_PAUSE_SECONDS, help="seconds")
    args = parser.parse_args()
    try:
        asyncio.run(_run(args.name, args.max_calls, args.pause))
    except CollectionStopped as exc:
        print(f"Coleta interrompida: {exc}.", file=sys.stderr)
        return 1
    finally:
        runs = load_check_runs(runs_path(args.name))
        print(f"{len(final_checks(runs))} grupos com resultado, {check_calls(runs)} chamadas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
