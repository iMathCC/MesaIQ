"""Measurement of the volume: sums, protections and report, only with invented data."""

import json
import subprocess
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import httpx
import pytest
from evals.real import volume
from evals.real.guard import leaks
from evals.real.source import SourceError
from evals.real.volume_database import (
    check_state,
    clean_environment,
    fictional_csv,
    invented_criticisms,
    measurement_url,
    report_queries,
)
from evals.real.volume_report import REPORT_PATH, render
from evals.real.volume_results import (
    RESULTS_PATH,
    Environment,
    Load,
    Moment,
    QueryTimes,
    RequestSet,
    Results,
    RoadmapResult,
    Run,
    SizeResult,
    StatisticsState,
    VectorLoad,
    percentile,
    summarize,
)

from mesaiq.application.dtos.import_reviews import RowErrorDetail
from mesaiq.application.use_cases.import_reviews import parse_review
from mesaiq.domain.month import Month
from mesaiq.infrastructure.parsers.csv_review_parser import CsvReviewParserImpl

SECRET_TEXT = "Texto inventado que não pode aparecer"
ADDRESS = "postgresql+asyncpg://user:senha-inventada@localhost:5433/"


# --- Sums -----------------------------------------------------------------------------------


def test_median_and_p95_use_measured_times() -> None:
    found = summarize([("200", float(n)) for n in range(100, 0, -1)], 100)
    assert (found.median, found.p95, found.maximum) == (50.5, 95.0, 100.0)
    assert percentile([3.0, 1.0, 2.0], 95) == 3.0
    assert percentile([7.0], 95) == 7.0


def test_errors_stay_in_the_sums() -> None:
    outcomes = [("200", 0.1)] * 97 + [("503", 9.0)] * 2 + [("sem resposta", 5.0)]
    found = summarize(outcomes, 100)
    assert found.done == 100
    assert found.errors == 3
    assert found.statuses == {"200": 97, "503": 2, "sem resposta": 1}
    assert found.maximum == 9.0
    assert found.p95 == 0.1
    assert not found.meets_criterion


@pytest.mark.parametrize(
    ("times", "planned", "expected"),
    [
        ([1.0] * 100, 100, True),
        ([0.1] * 95 + [30.0] * 5, 100, True),  # p95 is the 95th
        ([0.1] * 94 + [1.001] * 6, 100, False),
        ([0.1] * 99, 100, False),
        ([], 100, False),
    ],
)
def test_the_criterion(times: list[float], planned: int, expected: bool) -> None:
    assert summarize([("200", item) for item in times], planned).meets_criterion is expected


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def request(self, seconds: float, status: str = "200") -> volume.Request:
        def run(left: float) -> str:
            if seconds > left:
                self.now += left
                raise httpx.ReadTimeout(SECRET_TEXT)
            self.now += seconds
            if status == "caiu":
                raise httpx.ReadError(SECRET_TEXT)
            return status

        return run


def test_a_set_stops_at_the_limit_and_says_how_many_were_done() -> None:
    clock = Clock()
    found = volume.timed_set([clock.request(4)] * 10, limit=10, clock=clock)
    assert (found.planned, found.done, found.cut_after) == (10, 2, 2.0)
    assert found.median == 4
    exact = volume.timed_set([clock.request(5)] * 3, limit=10, clock=clock)
    assert (exact.done, exact.cut_after) == (2, 0)


def test_a_lost_connection_is_an_error_with_its_time() -> None:
    clock = Clock()
    found = volume.timed_set([clock.request(1), clock.request(3, "caiu")], clock=clock)
    assert found.statuses == {"200": 1, "sem resposta": 1}
    assert found.maximum == 3


# --- Protections ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        None,
        "",
        "não é endereço",
        ADDRESS + "mesaiq",
        ADDRESS + "mesaiq_demo",
        ADDRESS + "mesaiq_test",
        ADDRESS + "mesaiq_medicao2",
        ADDRESS,
        "postgresql://user:senha-inventada@localhost/mesaiq_medicao",
    ],
)
def test_any_other_database_is_refused(address: str | None) -> None:
    with pytest.raises(SourceError) as caught:
        measurement_url(address)
    assert "senha-inventada" not in str(caught.value)


def test_the_api_gets_no_key_and_no_other_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MESAIQ_GEMINI_API_KEY", "chave-inventada")
    monkeypatch.setenv("MESAIQ_UI_ENABLED", "true")
    environment = clean_environment(measurement_url(ADDRESS + "mesaiq_medicao"))
    assert [name for name in environment if name.startswith("MESAIQ_")] == ["MESAIQ_DATABASE_URL"]


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (httpx.Response(200, json={"items": [SECRET_TEXT] * 5}), "200"),
        (httpx.Response(200, json={"items": [SECRET_TEXT]}), "200 incompleta"),
        (httpx.Response(200, json={"detail": SECRET_TEXT}), "200 incompleta"),
        (httpx.Response(200, text=SECRET_TEXT), "200 incompleta"),
        (httpx.Response(500, json={"detail": SECRET_TEXT}), "500"),
    ],
)
def test_the_body_of_an_answer_is_dropped(answer: httpx.Response, expected: str) -> None:
    assert volume.outcome(answer, lambda body: len(body["items"]) == 5) == expected


def test_an_unexpected_error_shows_only_its_type(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError(SECRET_TEXT)

    monkeypatch.setattr(volume, "measure", fail)
    monkeypatch.setattr("signal.signal", lambda *_: None)
    monkeypatch.setattr("sys.argv", ["volume", "--rehearsal"])
    monkeypatch.setenv("MESAIQ_DATABASE_URL", ADDRESS + "mesaiq_medicao")
    assert volume.main() == 1
    shown = capsys.readouterr()
    assert shown.out == ""
    assert shown.err == "Erro RuntimeError, depois de: início.\n"


STATE_A = StatisticsState(
    tables=7,
    tables_without_autovacuum=7,
    analyze_runs=0,
    columns_with_statistics=0,
    estimated_reviews=-1,
)
STATE_B = STATE_A.model_copy(
    update={"analyze_runs": 7, "columns_with_statistics": 30, "estimated_reviews": 50}
)


def test_a_moment_under_the_wrong_state_stops_the_measurement() -> None:
    check_state(STATE_A, "A", 50)
    check_state(STATE_B, "B", 50)
    for state, moment in (
        (STATE_B, "A"),
        (STATE_A, "B"),
        (STATE_B.model_copy(update={"estimated_reviews": 49}), "B"),
        (STATE_A.model_copy(update={"tables_without_autovacuum": 6}), "A"),
    ):
        with pytest.raises(SourceError):
            check_state(state, moment, 50)


# --- Invented data --------------------------------------------------------------------------


def test_invented_criticisms_are_40_percent_and_repeatable() -> None:
    found = invented_criticisms(1000, "semente")
    assert len(found) == 400
    assert set(Counter(len(set(items)) for items in found.values())) == {1, 2}
    assert invented_criticisms(1000, "semente") == found
    assert invented_criticisms(1000, "outra") != found


def test_fictional_reviews_are_accepted_by_mesaiq() -> None:
    content = fictional_csv(300, 11, "semente")
    assert content == fictional_csv(300, 11, "semente")
    reviews = [parse_review(row, UUID(int=1)) for row in CsvReviewParserImpl().parse(content)]
    months = set()
    for review in reviews:
        assert not isinstance(review, RowErrorDetail)
        months.add((review.reviewed_at.year, review.reviewed_at.month))
    assert len(reviews) == 300
    assert months == {(2026, month) for month in range(1, 12)}


def test_the_questions_are_100_and_different() -> None:
    assert len(set(volume.QUESTIONS)) == 100


async def test_the_plans_use_the_queries_of_the_repository() -> None:
    queries = dict(await report_queries(UUID(int=1), Month(2026, 11), 100))
    assert len(queries) == 4
    assert "row_number()" in str(queries["Avaliações do mês"])


def test_the_time_of_a_plan() -> None:
    lines = ["Sort  (actual time=1..2)", "Planning Time: 1.500 ms", "Execution Time: 20.5 ms"]
    assert volume.plan_seconds(lines) == 0.022


# --- Stored numbers and report --------------------------------------------------------------


def example() -> Results:
    def requests(seconds: float) -> RequestSet:
        return summarize([("200", seconds)] * 99 + [("503", seconds)], 100)

    def moments(seconds: float) -> dict[Literal["A", "B"], Moment]:
        fine = summarize([("200", 0.25)] * 100, 100)
        return {
            "A": Moment(before=STATE_A, searches=fine, reports=requests(seconds), after=STATE_A),
            "B": Moment(before=STATE_B, searches=fine, reports=fine, after=STATE_B),
        }

    load = Load(seconds=2.5, calls=1, peak_mib=200)
    vectors = VectorLoad(seconds=600, calls=20, peak_mib=900, slowest_call=31, fastest_full_call=29)
    size = SizeResult(
        size=10_000,
        file_mib=4.8,
        imported=load,
        vectors=vectors,
        reviews_with_criticism=4000,
        criticisms=6000,
        months=101,
        first_search=3.2,
        requests_peak_mib=700,
        moments=moments(2.0),
    )
    roadmap = RoadmapResult(
        size=30_000,
        months=11,
        imported=load,
        moments=moments(20.0),
        query_seconds={"A": {"Contagem por mês": 0.1}, "B": {"Contagem por mês": 0.02}},
    )
    environment = Environment(
        processor="Inventado(R) 1 @ 1.80GHz",
        cores=2,
        memory_gib=11.4,
        system="Sistema 1.0",
        kernel="1.0-x",
        python="3.12.0",
        postgresql="16.0 (Debian 16.0-1.pgdg12+2)",
        pgvector="0.8",
        shared_buffers="128MB",
        fastembed="1",
        onnxruntime="1",
        mesaiq="1.2.0",
        commit="abc123",
        load_before=0.2,
        free_memory_gib=8,
        upload_limit_mib=32,
    )
    run = Run(date="29/12/2026", environment=environment, sizes=[size], roadmap=roadmap, minutes=90)
    return Results(runs=[run])


def test_the_report_starts_with_the_criteria() -> None:
    report = render(example())
    assert report.index("Critérios") < report.index("### Buscas")
    assert "| Busca | A, logo depois da carga | 250 ms | 0 | **cumprido** |" in report
    failed = "| Relatório | A, logo depois da carga | 2,00 s | 1 (1 de 503) | **não cumprido** |"
    assert failed in report
    assert "não terminou" not in report


def test_an_unfinished_run_says_so() -> None:
    run = example().runs[0].model_copy(update={"minutes": None, "sizes": [], "roadmap": None})
    report = render(Results(runs=[run]))
    assert "**Esta rodada não terminou.**" in report
    assert "O tamanho do critério não foi medido." in report


def test_two_runs_are_compared_before_their_details() -> None:
    first = example().runs[0]
    size = first.sizes[0]
    before, after = size.moments["A"], size.moments["B"]
    faster = before.model_copy(update={"reports": summarize([("200", 0.05)] * 100, 100)})
    slower = after.model_copy(update={"reports": summarize([("200", 0.3)] * 100, 100)})
    moments = {"A": faster, "B": slower}
    second = first.model_copy(update={"sizes": [size.model_copy(update={"moments": moments})]})

    report = render(Results(runs=[first, second]))
    comparison = report[report.index("## Comparação") : report.index("## Rodada 1")]

    assert comparison.count("**não cumprido**") == 1
    assert comparison.count("**cumprido**") == 7
    old, same = "2,00 s / 2,00 s / 2,00 s", "250 ms / 250 ms / 250 ms"
    assert f"| Relatório | 10.000 | A | {old} | 50 ms / 50 ms / 50 ms | — |" in comparison
    slow = "300 ms / 300 ms / 300 ms | mediana, p95, máximo |"
    assert f"| Relatório | 10.000 | B | {same} | {slow}" in comparison
    assert f"| Busca | 10.000 | A | {same} | {same} | — |" in comparison


def test_one_run_has_no_comparison_and_an_unfinished_one_is_still_compared() -> None:
    first = example().runs[0]
    assert "Comparação" not in render(example())
    second = first.model_copy(update={"minutes": None, "sizes": [], "roadmap": None})
    assert "| Tempo total | 90,0 min | não terminou |" in render(Results(runs=[first, second]))


def test_the_comparison_changes_no_section_of_a_run() -> None:
    results = Results.load(RESULTS_PATH)
    alone = render(Results(runs=results.runs[:1]))
    first = alone[alone.index("## Rodada 1") :].rstrip()
    assert first in render(results)


def test_the_numbers_survive_being_stored(tmp_path: Path) -> None:
    example().save(tmp_path / "numeros.json")
    assert Results.load(tmp_path / "numeros.json") == example()
    assert Results.load(tmp_path / "nenhum.json") == Results()


def test_the_first_run_is_stored_again_exactly_as_it_was(tmp_path: Path) -> None:
    """A new run rewrites the file: a new field may not appear in the old numbers."""
    first = Results(runs=Results.load(RESULTS_PATH).runs[:1])
    first.save(tmp_path / "numeros.json")
    stored = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))["runs"][0]
    assert json.loads((tmp_path / "numeros.json").read_text(encoding="utf-8"))["runs"] == [stored]
    assert "repository_queries" not in stored["roadmap"]


def test_each_run_keeps_its_plans() -> None:
    assert volume.plans_path(1).name == "volume_plans.md"
    assert volume.plans_path(1).exists()
    assert volume.plans_path(2).name == "volume_plans_2.md"


def test_the_direct_queries_are_in_the_report_only_when_measured() -> None:
    run = example().runs[0]
    assert run.roadmap is not None
    times = {"Cobertura (coverage)": QueryTimes(done=5, median=0.02, maximum=1.5)}
    roadmap = run.roadmap.model_copy(update={"repository_queries": {"A": times, "B": times}})
    results = Results(runs=[run.model_copy(update={"roadmap": roadmap})])
    row = "| Cobertura (coverage) | A, logo depois da carga | 20 ms | 1,50 s | 5 |"
    assert row in render(results)
    assert "Cobertura" not in render(example())
    assert Results.model_validate_json(results.model_dump_json()) == results


def _with_text(data: dict[str, Any]) -> None:
    data["runs"][0]["sizes"][0]["content"] = SECRET_TEXT


def _with_status(data: dict[str, Any]) -> None:
    data["runs"][0]["sizes"][0]["moments"]["A"]["reports"]["statuses"][SECRET_TEXT] = 1


def _with_long_label(data: dict[str, Any]) -> None:
    data["runs"][0]["environment"]["system"] = SECRET_TEXT * 5


@pytest.mark.parametrize("spoil", [None, _with_text, _with_status, _with_long_label])
def test_the_guard_accepts_only_numbers(
    tmp_path: Path, spoil: Callable[[dict[str, Any]], None] | None
) -> None:
    (tmp_path / "evals/real").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # noqa: S603, S607
    data = json.loads(example().model_dump_json())
    if spoil:
        spoil(data)
    (tmp_path / "evals/real" / RESULTS_PATH.name).write_text(json.dumps(data))
    assert bool(leaks(tmp_path)) is bool(spoil)


@pytest.mark.skipif(not RESULTS_PATH.exists(), reason="nothing was measured yet")
def test_the_published_report_is_the_one_of_the_stored_numbers() -> None:
    assert REPORT_PATH.read_text(encoding="utf-8") == render(Results.load(RESULTS_PATH))
