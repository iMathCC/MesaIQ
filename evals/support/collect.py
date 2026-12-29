"""Ask the real Gemini to check the statements of one set and save what happened.

    uv run python -m evals.support.collect --set dev --max-calls 10

One call checks a group of statements. ``--max-calls`` limits the whole file, including
earlier runs. Run the same command to continue. A group that got a response, even an invalid
one, is never sent again. A group without a response (HTTP 5xx, timeout, network) is sent
again up to 3 times, once per run, at least a minute after the last one. Groups interrupted
by a refusal of the provider (quota, key) or by a crash are also sent again. Everything stays
in the file. Uses no database.

The test set is only collected with the labels of the person complete, within the limit of
disagreement and committed.
"""

import argparse
import asyncio
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import get_args

from evals.answers.collect import (
    DEFAULT_PAUSE_SECONDS,
    MAX_CONSECUTIVE_FAILURES,
    CollectionStopped,
    _is_shared_refusal,
)
from evals.support.agreement import MAX_PROBLEMS, load_agreement
from evals.support.records import (
    HUMAN_LABELS_PATH,
    Batch,
    CheckOutcome,
    CheckRun,
    SetName,
    append_line,
    check_calls,
    expected_path,
    final_checks,
    items_path,
    load_batches,
    load_check_runs,
    runs_path,
)
from mesaiq.application.dtos.answers import TokenUsage
from mesaiq.application.dtos.support import ClaimVerdict
from mesaiq.application.ports.llm_provider import LLMInvalidResponseError, LLMProviderError
from mesaiq.application.ports.support_provider import SupportProvider
from mesaiq.application.services.support_checker import SupportCheckerService
from mesaiq.application.use_cases.answer_question import ANSWER_TIMEOUT_SECONDS
from mesaiq.config import get_settings
from mesaiq.infrastructure.ai.gemini_adapter import (
    PROVIDER_NAME,
    SUPPORT_PROMPT_VERSION,
    GeminiSupportAdapter,
)

MAX_ATTEMPTS = 4  # the first one and 3 more
MIN_SECONDS_BETWEEN_RUNS = 60


def _committed(paths: Sequence[Path]) -> bool:
    """Whether git has these files exactly as they are now."""
    command = ["git", "status", "--porcelain", "--", *map(str, paths)]
    # Fixed command, with paths of this module only.
    status = subprocess.run(  # noqa: S603
        command, cwd=paths[0].parent, capture_output=True, text=True, check=False
    )
    return status.returncode == 0 and not status.stdout


def require_valid_labels() -> None:
    """The person labels before the collection, so that no result can influence the labels."""
    try:
        agreement = load_agreement()
    except (OSError, ValueError) as exc:
        raise CollectionStopped(f"o teste ainda não pode ser coletado: {exc}") from exc
    if not agreement.valid:
        raise CollectionStopped(f"mais de {MAX_PROBLEMS} rótulos contrários ou em dúvida")
    if not _committed([HUMAN_LABELS_PATH, items_path("test"), expected_path("test")]):
        raise CollectionStopped("faça o commit dos itens e dos rótulos antes da coleta")


def _outcome_of(exc: LLMProviderError) -> CheckOutcome:
    if isinstance(exc, LLMInvalidResponseError):
        return CheckOutcome.FAILED
    return CheckOutcome.INTERRUPTED if _is_shared_refusal(exc) else CheckOutcome.UNAVAILABLE


def _check_retries(runs: Sequence[CheckRun], now: datetime) -> None:
    unanswered = [run for run in runs if run.outcome == CheckOutcome.UNAVAILABLE]
    done = final_checks(runs)
    attempts = Counter(run.batch for run in unanswered)
    if spent := [i for i, n in attempts.items() if n >= MAX_ATTEMPTS and i not in done]:
        raise CollectionStopped(f"sem resposta em {MAX_ATTEMPTS} tentativas: {', '.join(spent)}")
    last = max((datetime.fromisoformat(run.collected_at) for run in unanswered), default=None)
    if last and now - last < timedelta(seconds=MIN_SECONDS_BETWEEN_RUNS):
        raise CollectionStopped("espere um minuto depois da última queda")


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
        return record(_outcome_of(exc), exc.usage, str(exc))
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
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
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
    _check_retries(runs, now())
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
        failures = failures + 1 if run.outcome != CheckOutcome.CHECKED else 0
        if failures == MAX_CONSECUTIVE_FAILURES:
            raise CollectionStopped(f"{failures} falhas seguidas; última: {run.error}")
    return sent


async def _run(name: SetName, max_calls: int, pause_seconds: float) -> None:
    if name == "test":
        require_valid_labels()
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
