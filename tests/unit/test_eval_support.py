"""Support evaluation with invented data: files, labeler, collection and results by hand."""

import json
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from evals.answers.collect import CollectionStopped
from evals.answers.dataset import load_reviews
from evals.answers.records import LABELS_PATH, ClaimLabel
from evals.search.records import SearchReview
from evals.support.agreement import agreement_report, compare
from evals.support.agreement import main as agreement_main
from evals.support.collect import collect, require_valid_labels
from evals.support.label import label
from evals.support.records import (
    CLAIMS_PER_CALL,
    Batch,
    CheckOutcome,
    CheckRun,
    ExpectedLabel,
    HumanAnswer,
    HumanLabel,
    SetName,
    SupportItem,
    answer_batches,
    append_line,
    check_calls,
    expected_path,
    final_checks,
    items_path,
    load_batches,
    load_check_runs,
    load_human_labels,
    runs_path,
    shown_hash,
)
from evals.support.score import (
    agreed_report,
    answers_report,
    build_report,
    decision,
    item_verdicts,
    pairs_report,
    wilson,
)

from mesaiq.application.dtos.answers import Claim
from mesaiq.application.dtos.support import ClaimVerdict, Deviation
from mesaiq.application.ports.llm_provider import (
    LLMInvalidResponseError,
    LLMProviderError,
    LLMTimeoutError,
)
from mesaiq.infrastructure.ai.gemini_adapter import SUPPORT_PROMPT_VERSION
from tests.answer_fakes import ScriptedSupport, verdict

KIND = Deviation.GENERALIZATION

# --- frozen files. Messages show only ids: the test set must not be seen before its labels ---


@pytest.mark.parametrize(("name", "pairs"), [("dev", 30), ("test", 40)])
def test_each_review_has_one_faithful_and_one_distorted_claim(name: SetName, pairs: int) -> None:
    items = {item.id: item for item in SupportItem.load(items_path(name))}
    expected = ExpectedLabel.load(expected_path(name))
    assert set(items) == {found.id for found in expected}
    assert len(items) == len(expected) == pairs * 2
    by_pair: dict[str, list[ExpectedLabel]] = {}
    for found in expected:
        by_pair.setdefault(found.pair, []).append(found)
    assert len(by_pair) == pairs
    for pair, found_pair in by_pair.items():
        assert sorted(found.supported for found in found_pair) == [False, True], pair
        assert len({items[found.id].review for found in found_pair}) == 1, pair
        assert all((found.deviation is None) == found.supported for found in found_pair), pair
    assert {found.deviation for found in expected} == {None, *Deviation}
    assert len({item.review for item in items.values()}) == pairs
    assert any(found.hard and found.supported for found in expected)
    assert any(found.hard and not found.supported for found in expected)


def test_dev_and_test_share_no_review_and_the_known_case_is_in_dev() -> None:
    dev, test = (
        {item.review for item in SupportItem.load(items_path(name))} for name in ("dev", "test")
    )
    assert not dev & test
    assert "a056" in dev
    assert dev | test <= {review.id for review in load_reviews()}


@pytest.mark.parametrize("name", ["dev", "test"])
def test_the_prompt_has_no_text_of_the_items(name: SetName) -> None:
    # Whole file, not only the instruction: examples could hide anywhere in it.
    code = Path("src/mesaiq/infrastructure/ai/gemini_adapter.py").read_text(encoding="utf-8")
    code = " ".join(code.replace("\\\n", "").split()).lower()
    reviews = {review.id: review.content for review in load_reviews()}
    for item in SupportItem.load(items_path(name)):
        for text in (item.claim, reviews[item.review]):
            words = text.lower().split()
            runs = [" ".join(words[i : i + 5]) for i in range(max(len(words) - 4, 1))]
            shared = sum(run in code for run in runs)
            assert shared == 0, item.id


def test_the_chosen_prompt_is_the_one_that_was_run_on_dev() -> None:
    # Refuses if the instruction or an item has changed since the collection.
    runs = load_check_runs(runs_path("dev"))
    assert len(item_verdicts(load_batches("dev"), runs)) == 60


def test_the_report_has_the_results_computed_from_the_files() -> None:
    assert build_report() in Path("evals/support/REPORT.md").read_text(encoding="utf-8")


def test_the_file_to_label_gives_no_hint() -> None:
    lines = items_path("test").read_text(encoding="utf-8").splitlines()
    assert {frozenset(json.loads(line)) for line in lines} == {frozenset({"id", "review", "claim"})}
    ids = [json.loads(line)["id"] for line in lines]
    assert ids == [f"t{number:03}" for number in range(1, 81)]
    # The two items of a review are far apart, and never in the same call.
    seen: dict[str, int] = {}
    for position, line in enumerate(lines):
        review = json.loads(line)["review"]
        assert position - seen.setdefault(review, position) not in range(1, 10), review


@pytest.mark.parametrize(("name", "count"), [("dev", 60), ("test", 80), ("answers", 64)])
def test_calls_hold_different_reviews(name: SetName, count: int) -> None:
    batches = load_batches(name)
    assert sum(len(batch.claims) for batch in batches) == count
    if name != "answers":
        for batch in batches:
            assert len(batch.claims) == CLAIMS_PER_CALL
            assert len({claim.reviews[0].id for claim in batch.claims}) == CLAIMS_PER_CALL


# --- labeler ---------------------------------------------------------------------------

ITEMS = [SupportItem(id=f"t{n}", review="r1", claim=f"Afirmação {n}.") for n in range(1, 4)]
REVIEWS = {"r1": SearchReview(id="r1", restaurant="x", rating=2, content="Pizza fria.")}


def _answers(*given: str) -> Callable[[str], str]:
    pending = iter(given)

    def ask(_: str) -> str:
        try:
            return next(pending)
        except StopIteration:
            raise EOFError from None

    return ask


def test_labels_are_saved_at_once_and_continue_later(tmp_path: Path) -> None:
    path = tmp_path / "labels.jsonl"
    shown: list[str] = []
    assert label(ITEMS, REVIEWS, path, _answers("S", "talvez"), shown.append) == 2
    assert load_human_labels(path, ITEMS) == {"t1": "s"}
    assert "Responda s, n, ?, v ou q." in shown

    shown.clear()
    assert label(ITEMS, REVIEWS, path, _answers("n", "v", "?", "q"), shown.append) == 1
    assert load_human_labels(path, ITEMS) == {"t1": "s", "t2": "?"}
    text = "\n".join(shown)
    assert "Afirmação 1." not in text
    assert "Avaliação (nota 2): Pizza fria." in text

    assert label(ITEMS, REVIEWS, path, _answers("n"), shown.append) == 0
    assert label(ITEMS, REVIEWS, path, _answers(), shown.append) == 0


def test_a_changed_item_is_labeled_again_and_the_others_are_kept(tmp_path: Path) -> None:
    path = tmp_path / "labels.jsonl"
    label(ITEMS, REVIEWS, path, _answers("s", "n", "s"), lambda _: None)
    changed = [ITEMS[0], ITEMS[1].model_copy(update={"claim": "Outra."}), ITEMS[2]]
    assert load_human_labels(path, changed) == {"t1": "s", "t3": "s"}
    shown: list[str] = []
    assert label(changed, REVIEWS, path, _answers("s"), shown.append) == 0
    assert [text for text in shown if text.startswith("Afirmação")] == ["Afirmação: Outra."]


def test_the_labeler_never_reads_the_expected_labels() -> None:
    source = Path("evals/support/label.py").read_text(encoding="utf-8")
    assert "expected_path" not in source
    assert "ExpectedLabel" not in source


# --- collection ------------------------------------------------------------------------


def _batch(number: int, claims: int = 2, text: str = "Boa.") -> Batch:
    ids = [f"g{number}.{n}" for n in range(1, claims + 1)]
    return Batch(f"g{number}", ids, [Claim(text, [], []) for _ in ids])


async def _collect(
    path: Path,
    support: Any,
    max_calls: int = 100,
    model: str = "m1",
    text: str = "Boa.",
    minutes: int = 0,
) -> int:
    async def no_sleep(_: float) -> None:
        return None

    return await collect(
        batches=[_batch(n, text=text) for n in range(1, 5)],
        provider=support,
        path=path,
        model_name=model,
        max_calls=max_calls,
        pause_seconds=0,
        sleep=no_sleep,
        now=lambda: datetime.now(UTC) + timedelta(minutes=minutes),
    )


class QuotaError(Exception):
    code = 429


def _failing(error: Exception, cause: Exception | None = None) -> ScriptedSupport:
    async def hook() -> None:
        raise error from cause

    return ScriptedSupport(during=hook)


async def test_the_limit_counts_earlier_runs_and_the_collection_continues(tmp_path: Path) -> None:
    path = tmp_path / "runs.jsonl"
    with pytest.raises(CollectionStopped, match="2 usadas de 2"):
        await _collect(path, ScriptedSupport(), max_calls=2)
    support = ScriptedSupport()
    assert await _collect(path, support) == 2
    assert len(support.received) == 2
    assert check_calls(load_check_runs(path)) == 4
    assert await _collect(path, support) == 0


async def test_quota_stops_and_the_interruption_stays_in_the_file(tmp_path: Path) -> None:
    path = tmp_path / "runs.jsonl"
    quota = LLMProviderError("Gemini API error (HTTP 429)")
    with pytest.raises(CollectionStopped, match="429"):
        await _collect(path, _failing(quota, QuotaError()))
    assert final_checks(load_check_runs(path)) == {}
    assert await _collect(path, ScriptedSupport()) == 4
    outcomes = Counter(run.outcome for run in load_check_runs(path))
    assert outcomes == {"started": 5, "interrupted": 1, "checked": 4}


async def test_a_group_without_a_response_is_sent_again_in_another_run(tmp_path: Path) -> None:
    path = tmp_path / "runs.jsonl"
    down = _failing(LLMProviderError("Gemini API error (HTTP 503)"))
    with pytest.raises(CollectionStopped, match="3 falhas seguidas"):
        await _collect(path, down)
    assert len(down.received) == 3  # one attempt for each group
    with pytest.raises(CollectionStopped, match="espere um minuto"):
        await _collect(path, down)
    assert await _collect(path, ScriptedSupport(), minutes=2) == 4
    runs = load_check_runs(path)
    assert Counter(run.outcome for run in runs) == {"started": 7, "unavailable": 3, "checked": 4}
    assert {run.outcome for run in final_checks(runs).values()} == {CheckOutcome.CHECKED}


async def test_a_group_without_a_response_has_at_most_four_attempts(tmp_path: Path) -> None:
    path = tmp_path / "runs.jsonl"
    down = _failing(LLMTimeoutError("Gemini request failed: TimeoutError"))
    for _ in range(4):
        with pytest.raises(CollectionStopped, match="falhas seguidas"):
            await _collect(path, down, minutes=2)
    with pytest.raises(CollectionStopped, match="sem resposta em 4 tentativas: g1, g2, g3"):
        await _collect(path, down, minutes=2)
    assert len(down.received) == 12


@pytest.mark.parametrize(
    "support",
    [
        ScriptedSupport([verdict(1)]),  # one verdict is missing
        _failing(LLMInvalidResponseError("Gemini returned an empty response")),
    ],
)
async def test_an_invalid_response_is_never_sent_again(
    tmp_path: Path, support: ScriptedSupport
) -> None:
    path = tmp_path / "runs.jsonl"
    with pytest.raises(CollectionStopped, match="3 falhas seguidas"):
        await _collect(path, support)
    assert await _collect(path, ScriptedSupport()) == 1
    outcomes = Counter(run.outcome for run in final_checks(load_check_runs(path)).values())
    assert outcomes == {"failed": 3, "checked": 1}


@pytest.mark.parametrize("change", [{"model": "m2"}, {"text": "Outra."}])
async def test_other_models_or_statements_are_not_mixed(
    tmp_path: Path, change: dict[str, str]
) -> None:
    path = tmp_path / "runs.jsonl"
    await _collect(path, ScriptedSupport())
    with pytest.raises(CollectionStopped, match="outro modelo"):
        await _collect(path, ScriptedSupport(), **change)  # type: ignore[arg-type]


# --- results ---------------------------------------------------------------------------


def _run(batch: Batch, verdicts: list[ClaimVerdict] | None) -> list[CheckRun]:
    common: dict[str, Any] = {
        "batch": batch.id,
        "fingerprint": batch.fingerprint,
        "model_name": "m1",
        "prompt_version": SUPPORT_PROMPT_VERSION,
        "collected_at": "2026-12-29T00:00:00+00:00",
    }
    outcome = CheckOutcome.FAILED if verdicts is None else CheckOutcome.CHECKED
    return [
        CheckRun(**common, outcome=CheckOutcome.STARTED),
        CheckRun(
            **common,
            outcome=outcome,
            verdicts=verdicts or [],
            input_tokens=90,
            output_tokens=10,
            latency_seconds=2,
        ),
    ]


BATCHES = [_batch(1), _batch(2), _batch(3)]
# In each group the first statement is faithful and the second is distorted.
EXPECTED = [
    ExpectedLabel(
        id=id_,
        pair=batch.id,
        supported=id_.endswith(".1"),
        deviation=None if id_.endswith(".1") else KIND,
        hard=batch.id == "g1",
    )
    for batch in BATCHES
    for id_ in batch.item_ids
]
# g1: right. g2: both wrong. g3: the check failed.
RUNS = [
    *_run(BATCHES[0], [verdict(1), verdict(2, KIND)]),
    *_run(BATCHES[1], [verdict(1, KIND), verdict(2)]),
    *_run(BATCHES[2], None),
]


def test_a_failed_check_counts_as_nothing_detected() -> None:
    report = pairs_report(BATCHES, EXPECTED, RUNS)
    assert "| Distorções detectadas | 33.3% (1/3) | 100.0% (1/1) | 50.0% (1/2) |" in report
    assert (
        "| Afirmações fiéis barradas por engano | 33.3% (1/3) | 0.0% (0/1) | 50.0% (1/2) |"
        in report
    )
    assert "| Generalização | 33.3% (1/3) | 33.3% (1/3) |" in report
    assert "Distorções não detectadas: g2.2, g3.2. Fiéis barradas: g2.1." in report
    assert "| Tentativas | 3 |" in report
    assert "| Respostas em formato inválido | 33.3% (1/3) |" in report
    assert "| Tokens por resposta | média de 100, total 300 |" in report


def test_nothing_is_computed_while_a_group_has_no_response() -> None:
    started, ended = _run(BATCHES[2], None)
    down = ended.model_copy(update={"outcome": CheckOutcome.UNAVAILABLE, "latency_seconds": 30})
    with pytest.raises(ValueError, match="faltam grupos na coleta: 1"):
        pairs_report(BATCHES, EXPECTED, [*RUNS[:4], started, down])
    report = pairs_report(BATCHES, EXPECTED, [*RUNS[:4], started, down, *RUNS[4:]])
    assert "| Quedas, sem resposta do modelo | 25.0% (1/4) |" in report
    assert "| Tempo até cada queda | média de 30.0 s |" in report
    assert "isso deixa a resposta sem conferência" in report


@pytest.mark.parametrize(
    ("part", "whole", "interval"),
    [(34, 40, "70.9% a 92.9%"), (0, 40, "0.0% a 8.8%"), (40, 40, "91.2% a 100.0%")],
)
def test_confidence_interval(part: int, whole: int, interval: str) -> None:
    assert wilson(part, whole) == interval


@pytest.mark.parametrize(
    ("detected", "barred", "passed"),
    [(32, 2, True), (31, 2, False), (32, 3, False), (40, 0, True)],
)
def test_the_criterion_includes_its_limits(detected: int, barred: int, passed: bool) -> None:
    expected = [
        ExpectedLabel(
            id=f"{kind}{n}",
            pair=str(n),
            supported=kind == "f",
            deviation=None if kind == "f" else KIND,
            hard=False,
        )
        for n in range(40)
        for kind in "fd"
    ]
    verdicts = {
        found.id: verdict(1, KIND)
        if int(found.id[1:]) < (barred if found.supported else detected)
        else verdict(1)
        for found in expected
    }
    assert decision(expected, verdicts).startswith("**Critério: aprovado") == passed


def test_agreement_between_the_person_and_the_expected_labels() -> None:
    human: dict[str, HumanAnswer] = {
        "g1.1": "s",
        "g1.2": "n",
        "g2.1": "?",
        "g2.2": "s",
        "g3.1": "s",
        "g3.2": "n",
    }
    agreement = compare(EXPECTED, human)
    report = agreement_report(agreement)
    assert "| Igual ao esperado | 66.7% (4/6) |" in report
    assert "| Contrário ao esperado | 16.7% (1/6) |" in report
    assert "| Dúvida | 16.7% (1/6) |" in report
    assert "Contrários: g2.2. Dúvidas: g2.1." in report
    secondary = agreed_report(EXPECTED, agreement, item_verdicts(BATCHES, RUNS))
    assert "| Distorções detectadas | 50.0% (1/2) |" in secondary
    with pytest.raises(ValueError, match="faltam 1 rótulos"):
        compare(EXPECTED, {k: v for k, v in human.items() if k != "g1.1"})


# --- the test set waits for the labels ---------------------------------------------------


def _label_test_set(path: Path, wrong: int, doubts: int, missing: int = 0) -> None:
    """Agree with everything except the first items."""
    expected = {found.id: found.supported for found in ExpectedLabel.load(expected_path("test"))}
    items = SupportItem.load(items_path("test"))
    for n, item in enumerate(items[missing:]):
        right = "s" if expected[item.id] else "n"
        opposite = "n" if expected[item.id] else "s"
        answer = opposite if n < wrong else "?" if n < wrong + doubts else right
        record = {"id": item.id, "shown": shown_hash(item), "answer": answer}
        append_line(path, HumanLabel.model_validate(record))


@pytest.mark.parametrize(
    ("wrong", "doubts", "missing", "error"),
    [
        (0, 0, 80, "faltam 80 rótulos"),
        (0, 0, 1, "faltam 1 rótulos"),
        (5, 4, 0, "mais de 8 rótulos"),
        (5, 3, 0, "faça o commit"),  # within the limit, but not committed
    ],
)
def test_the_test_set_is_only_collected_with_valid_labels(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    wrong: int,
    doubts: int,
    missing: int,
    error: str,
) -> None:
    path = tmp_path / "labels.jsonl"
    _label_test_set(path, wrong, doubts, missing)
    monkeypatch.setattr("evals.support.agreement.HUMAN_LABELS_PATH", path)
    monkeypatch.setattr("evals.support.collect.HUMAN_LABELS_PATH", path)
    with pytest.raises(CollectionStopped, match=error):
        require_valid_labels()
    # The command shows the agreement without a collection, and fails when it is not valid.
    assert agreement_main() == (0 if error == "faça o commit" else 1)


def test_valid_and_committed_labels_allow_the_collection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "labels.jsonl"
    _label_test_set(path, wrong=8, doubts=0)
    monkeypatch.setattr("evals.support.agreement.HUMAN_LABELS_PATH", path)
    monkeypatch.setattr("evals.support.collect._committed", lambda _: True)
    require_valid_labels()


def test_incomplete_or_foreign_results_are_refused() -> None:
    with pytest.raises(ValueError, match="faltam grupos na coleta: 1"):
        pairs_report(BATCHES, EXPECTED, RUNS[:-1])
    with pytest.raises(ValueError, match="outro prompt"):
        pairs_report([*BATCHES[:2], _batch(3, text="Outra.")], EXPECTED, RUNS)
    with pytest.raises(ValueError, match="rótulos esperados"):
        pairs_report(BATCHES, EXPECTED[:-1], RUNS)
    mixed = [run.model_copy(update={"model_name": "m2"}) for run in RUNS[:2]] + RUNS[2:]
    with pytest.raises(ValueError, match="mistura modelos"):
        pairs_report(BATCHES, EXPECTED, mixed)


def test_the_64_labeled_answers_are_measured_apart() -> None:
    batches = answer_batches()
    runs = [
        run
        for batch in batches
        for run in _run(batch, [verdict(n) for n in range(1, len(batch.claims) + 1)])
    ]
    report = answers_report(batches, ClaimLabel.load(LABELS_PATH), runs)
    assert "| Sustentadas | 0.0% (0/61) |" in report
    assert "| Sustentadas em parte | 0.0% (0/3) |" in report


def test_lines_are_appended(tmp_path: Path) -> None:
    path = tmp_path / "x.jsonl"
    for run in RUNS:
        append_line(path, run)
    assert load_check_runs(path) == RUNS
