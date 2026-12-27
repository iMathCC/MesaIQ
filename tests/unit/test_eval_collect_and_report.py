"""Collection and report of the evaluation, with a fake model (no network)."""

from pathlib import Path

import pytest
from evals.collect import CollectionStopped, collect
from evals.records import Answer, LabeledReview, Outcome, load_answers, load_labels
from evals.report import build_report

from mesaiq.application.dtos.analysis import AnalysisConfig, AnalysisResult, AspectResult
from mesaiq.application.ports.llm_provider import LLMInvalidResponseError, LLMProviderError
from mesaiq.domain.enums import AspectCategory, Sentiment

CONFIG = AnalysisConfig("gemini", "m1", "v1")


def _review(
    review_id: str, sentiment: str = "positive", *, uncertain: bool = False
) -> LabeledReview:
    return LabeledReview(
        id=review_id,
        content=f"Boa comida | {review_id}",
        sentiment=sentiment,
        aspects={"food_quality": ["positive"]},
        uncertain=uncertain,
        aspects_adjusted_by_ai=False,
    )


def _result(sentiment: Sentiment = Sentiment.POSITIVE, *evidence: str) -> AnalysisResult:
    return AnalysisResult(
        overall_sentiment=sentiment,
        summary="Gostou.",
        aspects=[
            AspectResult(
                category=AspectCategory.FOOD_QUALITY, sentiment=Sentiment.POSITIVE, evidence=text
            )
            for text in evidence or ("comida",)
        ],
    )


def _api_error(code: int) -> LLMProviderError:
    cause = RuntimeError("api")
    cause.code = code  # type: ignore[attr-defined]
    error = LLMProviderError(f"Gemini API error (HTTP {code})")
    error.__cause__ = cause
    return error


class ScriptedLLM:
    def __init__(self, *answers: AnalysisResult | Exception) -> None:
        self.answers = list(answers)
        self.calls: list[str] = []

    async def analyze_review(self, content: str) -> AnalysisResult:
        self.calls.append(content)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


async def _run(
    llm: ScriptedLLM, reviews: list[LabeledReview], path: Path, limit: int | None = None
) -> list[float]:
    pauses: list[float] = []

    async def sleep(seconds: float) -> None:
        pauses.append(seconds)

    await collect(
        llm=llm,
        config=CONFIG,
        reviews=reviews,
        path=path,
        limit=limit,
        pause_seconds=2.5,
        sleep=sleep,
    )
    return pauses


async def test_collection_continues_from_where_it_stopped(tmp_path: Path) -> None:
    path = tmp_path / "r.jsonl"
    reviews = [_review(f"r{i}") for i in range(4)]
    assert await _run(ScriptedLLM(_result()), reviews, path, limit=1) == []

    llm = ScriptedLLM(_result(), _result(), _result())
    assert await _run(llm, reviews, path) == [2.5, 2.5]
    assert llm.calls == [r.content for r in reviews[1:]]
    answers = load_answers(path)
    assert list(answers) == ["r0", "r1", "r2", "r3"]
    first = answers["r0"]
    assert (first.model_name, first.prompt_version, first.outcome) == ("m1", "v1", "completed")
    assert first.collected_at and first.latency_seconds >= 0

    assert await _run(ScriptedLLM(), reviews, path) == []


@pytest.mark.parametrize(
    "refusal", [_api_error(429), _api_error(401), LLMProviderError("answered with another model")]
)
async def test_refusal_stops_at_once_and_keeps_what_was_saved(
    tmp_path: Path, refusal: LLMProviderError
) -> None:
    path = tmp_path / "r.jsonl"
    llm = ScriptedLLM(_result(), refusal, _result())
    with pytest.raises(CollectionStopped, match=str(refusal)[:10]):
        await _run(llm, [_review("a"), _review("b"), _review("c")], path)
    assert len(llm.calls) == 2
    assert list(load_answers(path)) == ["a"]


async def test_failures_and_rejected_evidence_are_saved(tmp_path: Path) -> None:
    path = tmp_path / "r.jsonl"
    llm = ScriptedLLM(
        LLMInvalidResponseError("empty"),
        _result(Sentiment.POSITIVE, "comida", "inventada", "outra"),
        _api_error(503),
    )
    await _run(llm, [_review("a"), _review("b"), _review("c")], path)
    answers = load_answers(path)
    assert [a.outcome for a in answers.values()] == ["failed", "rejected", "failed"]
    rejected = answers["b"]
    assert (rejected.evidence_total, rejected.evidence_rejected) == (3, 2)
    assert rejected.response is not None  # kept for inspection
    assert rejected.accepted is None  # but never counted as an answer


async def test_repeated_failures_stop_the_collection(tmp_path: Path) -> None:
    llm = ScriptedLLM(*[_api_error(503) for _ in range(5)])
    with pytest.raises(CollectionStopped, match="3 falhas seguidas"):
        await _run(llm, [_review(str(i)) for i in range(5)], tmp_path / "r.jsonl")
    assert len(llm.calls) == 3


def _answer(review_id: str, sentiment: Sentiment, outcome: Outcome = Outcome.COMPLETED) -> Answer:
    return Answer(
        review_id=review_id,
        provider_name="gemini",
        model_name="m1",
        prompt_version="v1",
        collected_at="2026-12-27T12:00:00+00:00",
        latency_seconds=1.0,
        outcome=outcome,
        error=None if outcome == Outcome.COMPLETED else "1 of 1 evidence",
        evidence_total=1,
        evidence_rejected=0 if outcome == Outcome.COMPLETED else 1,
        response=_result(sentiment),
    )


def test_report_keeps_rejected_answers_in_the_total() -> None:
    labels = [
        _review("a"),
        _review("b", "negative"),
        _review("c", uncertain=True),
        _review("d", "mixed"),
    ]
    answers = {
        "a": _answer("a", Sentiment.POSITIVE),
        "b": _answer("b", Sentiment.POSITIVE),
        "c": _answer("c", Sentiment.POSITIVE, Outcome.REJECTED),
        "d": _answer("d", Sentiment.NEUTRAL),
    }
    report = build_report(labels, answers)

    # Not mixed: a is right, b is wrong, c was rejected although it said the right class.
    assert "| Todas | modelo | 33.3% (1/3) |" in report
    assert "| Só as respondidas | modelo | 50.0% (1/2) |" in report
    assert "são as 1 avaliações sem resposta aceita (1 of 1 evidence: 1)" in report
    assert "| Claras | modelo | 50.0% (1/2) |" in report
    assert "| Duvidosas | modelo | 0.0% (0/1) |" in report
    assert "| Todas | regra ingênua (sempre positivo) | 66.7% (2/3) |" in report
    assert "| Respostas reprovadas nas verificações | 25.0% (1/4) |" in report
    assert "- 1 of 1 evidence: 25.0% (1/4)" in report
    assert "| b | Boa comida \\| b | negativo | positivo |" in report
    assert "sem resposta: reprovada (1 of 1 evidence); dizia positivo" in report
    # Mixed: only what was answered.
    assert "neutro: 100.0% (1/1)." in report
    # Aspects: found in a, b and d; missed in c.
    answered = (
        "| Só as respondidas (3), categoria e sentimento | 100.0% (3/3) | 100.0% (3/3) | 1.00 |"
    )
    assert answered in report
    assert "Observação" not in report  # written for another model and prompt
    assert "| Todas (4), categoria e sentimento | 100.0% (3/3) | 75.0% (3/4) | 0.86 |" in report


def test_report_needs_every_answer() -> None:
    with pytest.raises(ValueError, match="faltam 1 respostas: b"):
        build_report([_review("a"), _review("b")], {"a": _answer("a", Sentiment.POSITIVE)})


def test_labels_file_is_complete() -> None:
    labels = load_labels()
    assert len({review.id for review in labels}) == 50


async def test_unicode_line_breaks_in_an_answer_do_not_break_the_file(tmp_path: Path) -> None:
    path = tmp_path / "r.jsonl"
    result = _result().model_copy(update={"summary": "a\u2028b\u2029c\u0085d\ne"})
    await _run(ScriptedLLM(result), [_review("a")], path)
    saved = load_answers(path)["a"].response
    assert saved is not None and saved.summary == result.summary
