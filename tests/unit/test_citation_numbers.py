"""Numbers and dates of a claim, in Brazilian Portuguese, against the cited sources."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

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
from mesaiq.application.services.number_reader import read_figures
from mesaiq.domain.entities.review import Review

RESTAURANT = uuid4()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("média 4,5", [(4.5, 1, "plain")]),
        ("média 4.5", [(4.5, 1, "plain")]),
        ("1.234 avaliações", [(1234, 0, "plain")]),
        ("1.234,5", [(1234.5, 1, "plain")]),
        ("66,7%", [(66.7, 1, "percent")]),
        ("67 %", [(67, 0, "percent")]),
        ("67 por cento", [(67, 0, "percent")]),
        ("vinte por cento", [(20, 0, "percent")]),
        ("cem por cento", [(100, 0, "percent")]),
        ("Metade delas", [(50, 0, "percent")]),
        ("Vinte e três", [(23, 0, "plain")]),
        ("cento e vinte e uma", [(121, 0, "plain")]),
        ("dois mil e trezentos", [(2300, 0, "plain")]),
        ("mil e duzentas", [(1200, 0, "plain")]),
        ("quatro vírgula cinco", [(4.5, 1, "plain")]),
        ("quatro e meio", [(4.5, 1, "plain")]),
        ("de cinco a dez minutos", [(5, 0, "plain"), (10, 0, "plain")]),
        ("três quatro", [(3, 0, "plain"), (4, 0, "plain")]),
        ("nota 2", [(2, 0, "rating")]),
        ("uma estrela", [(1, 0, "rating")]),
        ("menos 3", [(-3, 0, "plain")]),
        ("\uff14 mesas", [(4, 0, "plain")]),  # full-width digit
        # Not read, as documented.
        ("uma pizza e um suco, primeiro pedido, vários clientes, nenhum garçom", []),
    ],
)
def test_reads_numbers(text: str, expected: list[tuple[float, int, str]]) -> None:
    found = read_figures(text)
    assert [(n.value, n.decimals, n.kind) for n in found.numbers] == expected
    assert found.dates == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("em 10/10/2026", (10, 10, 2026)),
        ("em 2026-10-05", (5, 10, 2026)),
        ("em 3 de março de 2026", (3, 3, 2026)),
        ("em outubro de 2026", (None, 10, 2026)),
        ("em 2026", (None, None, 2026)),
        ("dia 5/10", (5, 10, None)),
    ],
)
def test_reads_dates(text: str, expected: tuple[int | None, int | None, int | None]) -> None:
    found = read_figures(text)
    assert [(d.day, d.month, d.year) for d in found.dates] == [expected]
    assert found.numbers == []


def _metric(value: float, unit: MetricUnit, rating: int | None = None) -> Metric:
    return Metric("m", "x", value, unit, 40, Period(date(2026, 10, 1), date(2026, 10, 31)), rating)


COUNT = _metric(12, MetricUnit.COUNT)
RATING_1 = _metric(12, MetricUnit.COUNT, rating=1)
AVERAGE = _metric(4.47, MetricUnit.AVERAGE)
PERCENT = _metric(66.67, MetricUnit.PERCENT)
REVIEW = Review(
    restaurant_id=RESTAURANT,
    source_system="google",
    external_id="r1",
    rating=2,
    content="Esperei 40 minutos por três pratos, 30% mais caro, em 05/10.",
    reviewed_at=datetime(2026, 10, 12, tzinfo=UTC),
)


def _accepts(text: str, source: Metric | Review) -> bool:
    evidence = Evidence()
    claim = DraftClaim(text=text)
    if isinstance(source, Review):
        evidence.reviews[source.id] = source
        claim.review_ids.append(source.id)
    else:
        evidence.metrics[source.id] = source
        claim.metric_ids.append(source.id)
    draft = DraftAnswer(status=AnswerStatus.ANSWERED, claims=[claim])
    try:
        return bool(CitationVerifierService().verify(draft, evidence, RESTAURANT))
    except UngroundedAnswerError:
        return False


@pytest.mark.parametrize(
    ("text", "source"),
    [
        ("São 12 avaliações", COUNT),
        ("São doze avaliações", COUNT),
        ("Doze avaliações têm nota 1", RATING_1),
        ("Doze avaliações têm uma estrela", RATING_1),
        ("A média é 4,47", AVERAGE),
        ("A média é 4,5", AVERAGE),
        ("A nota média é quatro vírgula cinco", AVERAGE),
        ("66,67% são negativas", PERCENT),
        ("66,7% são negativas", PERCENT),
        ("67% são negativas", PERCENT),
        ("Sessenta e sete por cento são negativas", PERCENT),
        ("Em outubro de 2026 foram 12", COUNT),
        ("Esperou quarenta minutos por 3 pratos", REVIEW),
        ("Achou trinta por cento mais caro", REVIEW),
        ("Deu nota 2 em 12/10/2026", REVIEW),
        ("O pedido foi em 5/10", REVIEW),
    ],
)
def test_supported_figures(text: str, source: Metric | Review) -> None:
    assert _accepts(text, source)


@pytest.mark.parametrize(
    ("text", "source"),
    [
        ("São 13 avaliações", COUNT),
        ("São treze avaliações", COUNT),
        ("São 12,4 avaliações", COUNT),
        ("São 12%", COUNT),
        ("São 40 avaliações", COUNT),  # how many were counted is not the value
        ("Uma avaliação tem 1 crítica", RATING_1),
        ("Doze avaliações têm nota 2", RATING_1),
        ("A média é 4,4", AVERAGE),
        ("A média é 4,6", AVERAGE),
        ("A média é 4", AVERAGE),  # too rough
        ("A média é 5", AVERAGE),
        ("66% são negativas", PERCENT),
        ("66,6% são negativas", PERCENT),
        ("São 66,67 avaliações", PERCENT),
        ("Metade é negativa", PERCENT),
        ("Em novembro de 2026 foram 12", COUNT),
        ("Esperou 40% do tempo", REVIEW),
        ("Esperou 50 minutos", REVIEW),
        ("Duas pessoas reclamaram", REVIEW),  # the rating is not an amount
        ("Deu nota 3", REVIEW),
        ("Foi em 13/10/2026", REVIEW),
        ("Versão 1.2.3", REVIEW),
    ],
)
def test_unsupported_figures(text: str, source: Metric | Review) -> None:
    assert not _accepts(text, source)


def test_review_of_another_restaurant_is_refused_even_if_retrieved() -> None:
    evidence = Evidence(reviews={REVIEW.id: REVIEW})
    draft = DraftAnswer(
        status=AnswerStatus.ANSWERED, claims=[DraftClaim(text="Ruim.", review_ids=[REVIEW.id])]
    )
    with pytest.raises(UngroundedAnswerError, match="review_of_another_restaurant"):
        CitationVerifierService().verify(draft, evidence, uuid4())
