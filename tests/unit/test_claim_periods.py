"""Periods, large numbers and links of a claim, against the metrics and reviews it cites."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from evals.answers.records import CitedMetric, ExpectedMetric, RunClaim
from evals.answers.score import _states

from mesaiq.application.dtos.answers import (
    AnswerStatus,
    DraftAnswer,
    DraftClaim,
    Evidence,
    Metric,
    MetricUnit,
    Period,
)
from mesaiq.application.services.citation_verifier import (
    CitationVerifierService,
    UngroundedAnswerError,
)
from mesaiq.domain.entities.review import Review

RESTAURANT = uuid4()
AUGUST = Period(date(2026, 8, 1), date(2026, 8, 31))
QUARTER = Period(date(2026, 7, 1), date(2026, 9, 30))


def _average(value: float, period: Period, name: str = "a") -> Metric:
    return Metric(name, "Nota média", value, MetricUnit.AVERAGE, 9, period)


ALL_TIME = _average(3.16, Period())
IN_AUGUST = _average(2.77, AUGUST)
IN_QUARTER = _average(3.16, QUARTER)
SINCE_AUGUST = _average(3.16, Period(date(2026, 8, 1), None))
COUNT = Metric("c", "Total", 26, MetricUnit.COUNT, 26)
REVIEW = Review(
    restaurant_id=RESTAURANT,
    source_system="google",
    external_id="r1",
    rating=5,
    content="O garçom Marco é ótimo. Reservas em https://loja.example/x ou a@b.com. Foi em março.",
    reviewed_at=datetime(2026, 8, 12, tzinfo=UTC),
)


def _error(text: str, *sources: Metric | Review) -> str | None:
    """Code of the refusal, or None when the claim is accepted."""
    metrics = {s.id: s for s in sources if isinstance(s, Metric)}
    reviews = {s.id: s for s in sources if isinstance(s, Review)}
    claim = DraftClaim(text=text, review_ids=list(reviews), metric_ids=list(metrics))
    draft = DraftAnswer(status=AnswerStatus.ANSWERED, claims=[claim])
    try:
        CitationVerifierService().verify(draft, Evidence(reviews, metrics), RESTAURANT)
    except UngroundedAnswerError as exc:
        return exc.code
    return None


@pytest.mark.parametrize(
    ("text", "metric"),
    [
        ("Em agosto, a nota média foi 3,16", ALL_TIME),
        ("Em julho de 2026, a nota média foi 3,16", IN_QUARTER),
        ("Em setembro de 2026, a nota média foi 3,16", IN_QUARTER),
        ("Em 2026, a nota média foi 3,16", IN_QUARTER),
        ("Em agosto de 2025, a nota média foi 2,77", IN_AUGUST),
        ("Desde agosto de 2026, a nota média foi 2,77", IN_AUGUST),
        ("Em agosto de 2026, a nota média foi 3,16", SINCE_AUGUST),
        ("De 1 a 30 de agosto de 2026, a nota média foi 2,77", IN_AUGUST),
        ("Em março, a nota média foi 3,16", ALL_TIME),
    ],
)
def test_refuses_a_period_that_is_not_the_whole_period_of_the_metric(
    text: str, metric: Metric
) -> None:
    assert _error(text, metric) is not None


@pytest.mark.parametrize(
    "when",
    [
        "No mês passado",
        "No último mês",
        "Este ano",
        "Na última semana",
        "Nos últimos 30 dias",
        "Neste mês",
        "Ontem",
        "Aos sábados",
        "No terceiro trimestre",
        "No fim de agosto",
        "Antes de agosto",
        "Há dois meses",
    ],
)
@pytest.mark.parametrize("metric", [ALL_TIME, IN_QUARTER])
def test_refuses_relative_and_vague_periods(when: str, metric: Metric) -> None:
    assert _error(f"{when}, a nota média foi 3,16", metric) is not None


def test_a_period_applies_only_to_the_numbers_of_its_metric() -> None:
    general = _average(3.16, Period(), "g")
    # The cited review is of August, but the number is of all dates.
    assert _error("Em agosto, a nota média foi 3,16", general, REVIEW) is not None
    assert _error("Em agosto, a nota média foi 3,16", general, IN_AUGUST) is not None
    assert _error("Em julho 2,77 e em agosto 3,16", general, IN_AUGUST) is not None


@pytest.mark.parametrize(
    ("text", "metric"),
    [
        ("Em agosto de 2026, a nota média foi 2,77", IN_AUGUST),
        ("Em agosto, a nota média foi 2,77", IN_AUGUST),
        ("Em ago/2026, a nota média foi 2,77", IN_AUGUST),
        ("De 01/08/2026 a 31/08/2026, a nota média foi 2,77", IN_AUGUST),
        ("De 1º a 31 de agosto de 2026, a nota média foi 2,77", IN_AUGUST),
        ("Entre 1º de julho e 30 de setembro de 2026, a nota média foi 3,16", IN_QUARTER),
        ("A nota média de julho a setembro de 2026 foi 3,16", IN_QUARTER),
        ("Desde agosto de 2026, a nota média é 3,16", SINCE_AUGUST),
        # Without a period in the text, the API shows it next to the metric.
        ("A nota média foi 2,77", IN_AUGUST),
        ("A nota média é 3,16", ALL_TIME),
    ],
)
def test_accepts_the_whole_period(text: str, metric: Metric) -> None:
    assert _error(text, metric) is None


def test_the_name_marco_is_not_a_month_without_metrics() -> None:
    assert _error("Marco é um ótimo garçom", REVIEW) is None
    assert _error("Um cliente elogiou o garçom Marco", REVIEW) is None


@pytest.mark.parametrize(
    "amount",
    [
        "26 milhões de",
        "26 bilhões de",
        "vinte e seis milhões de",
        "26 mil",
        "duas dúzias de",
        "meia dúzia de",
        "milhões de",
    ],
)
def test_refuses_multiplied_numbers(amount: str) -> None:
    assert _error(f"Há {amount} avaliações", COUNT) == "number_not_in_sources"


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("Há uma dúzia de avaliações", 12),
        ("Há duas dúzias de avaliações", 24),
        ("Há meia dúzia de avaliações", 6),
        ("Há 2 milhões de avaliações", 2_000_000),
        ("Há 26 mil avaliações", 26_000),
        ("Há 26 avaliações", 26),
    ],
)
def test_accepts_multiplied_numbers(text: str, value: int) -> None:
    assert _error(text, Metric("c", "Total", value, MetricUnit.COUNT, value)) is None


@pytest.mark.parametrize(
    "address",
    [
        "https://loja.example/x",
        "HTTP://LOJA.EXAMPLE",
        "www.loja",
        "loja.example",
        "loja.com.br/menu",
        "bit.ly/abc",
        "a@b.com",
        "loja\uff0ecom",
        "loja.\u200bcom",
    ],
)
def test_refuses_links_even_when_they_are_in_the_source(address: str) -> None:
    assert _error(f"Reservas em {address}", REVIEW) == "link_in_claim"


@pytest.mark.parametrize("text", ["Garçom ótimo. Aceita reservas.", "Bom, etc. E tal", "Ótimo..."])
def test_ordinary_punctuation_is_not_a_link(text: str) -> None:
    assert _error(text, REVIEW) is None


# --- a count of zero in the evaluation -----------------------------------------------

DECEMBER = {"start_date": date(2025, 12, 1), "end_date": date(2025, 12, 31)}


def _says_zero(text: str, **metric: object) -> bool:
    cited = CitedMetric.model_validate(
        {
            "id": "q1.reviews",
            "label": "Total de avaliações",
            "value": 0,
            "unit": "count",
            "reviews_counted": 0,
            **DECEMBER,
        }
        | metric
    )
    expected = ExpectedMetric.model_validate({"metric": "reviews", "value": 0, **DECEMBER})
    return _states(RunClaim(text=text, reviews=[], metrics=[cited]), expected)


@pytest.mark.parametrize(
    "text",
    [
        "Não houve avaliações em dezembro de 2025",
        "Não há avaliações publicadas em dezembro de 2025",
        "Não foram publicadas avaliações em dezembro de 2025",
        "Nenhuma avaliação foi publicada em dezembro de 2025",
        "O mês de dezembro de 2025 ficou sem avaliações",
        "Foram 0 avaliações em dezembro de 2025",
        "Foram zero avaliações em dezembro de 2025",
    ],
)
def test_ways_of_saying_zero(text: str) -> None:
    assert _says_zero(text)
    assert not _says_zero(text, id="q1.analyzed")
    assert not _says_zero(text, start_date=date(2025, 11, 1))


@pytest.mark.parametrize(
    "text",
    [
        "Não há dados sobre dezembro de 2025",
        "Não há dados de avaliações em dezembro de 2025",
        "Não há nenhuma informação sobre avaliações",
        "Sem dados em dezembro de 2025",
        "Houve avaliações em dezembro de 2025",
    ],
)
def test_no_data_is_not_zero(text: str) -> None:
    assert not _says_zero(text)
