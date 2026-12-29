"""The HTML of the monthly report: sentences, numbers and untrusted text."""

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.priorities import (
    CategoryReport,
    CriticismEvidence,
    MonthCount,
    PriorityReport,
)
from mesaiq.application.services.trend import Trend, TrendDirection, compare_months
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.entities.review import Review
from mesaiq.domain.enums import AspectCategory
from mesaiq.domain.exceptions import InvalidMonthError
from mesaiq.domain.month import Month
from mesaiq.presentation.report import (
    INVALID_MONTH_MESSAGE,
    MEASURED_CONFIG,
    MEASURED_REVIEWS,
    MEASURED_SERVICE_FOUND,
    MEASURED_SERVICE_RIGHT,
    MEASUREMENT_URL,
    ORDER_NOTE,
    OTHER_NOT_COMPARED_NOTE,
    OTHER_NOTE,
    REPORT_UNAVAILABLE_MESSAGE,
    format_report,
    month_label,
    report_error_message,
)
from tests.ui_samples import MALICIOUS, RESTAURANT_ID, review
from tests.unit.test_ui_formatting import Page

AUGUST, JULY = Month(2026, 8), Month(2026, 7)
FOOD, SERVICE = AspectCategory.FOOD_QUALITY, AspectCategory.CUSTOMER_SERVICE
EVALS_REPORT = Path(__file__).parents[2] / "evals" / "REPORT.md"


def evidence(count: int, content: str = "Ruim.", excerpt: str | None = None) -> CriticismEvidence:
    return CriticismEvidence(review(content, external_id=f"r{count}"), [excerpt or content])


def item(
    category: AspectCategory,
    reviews: int,
    direction: TrendDirection = TrendDirection.NO_CLEAR_CHANGE,
    *,
    percentage: float = 12.9,
    previous: tuple[int, float | None] = (0, 0.0),
    shown: list[CriticismEvidence] | None = None,
) -> CategoryReport:
    if shown is None:
        shown = [evidence(number) for number in range(min(reviews, 20))]
    before = previous[1]
    compared = before is not None and direction != TrendDirection.NOT_COMPARABLE
    trend = Trend(direction, percentage - (before or 0) if compared else None)
    return CategoryReport(
        category, reviews, percentage, 2.0, previous[0], previous[1], trend, shown
    )


def compared(current: tuple[int, int], previous: tuple[int, int]) -> Page:
    """A card with the real trend, from (reviews with the criticism, reviews analyzed)."""
    (reviews, total), (before, total_before) = current, previous
    trend = compare_months(
        count=reviews, total=total, previous_count=before, previous_total=total_before
    )
    card = CategoryReport(
        FOOD, reviews, 100 * reviews / total, 2.0, before, 100 * before / total_before, trend, []
    )
    return page(
        card,
        month=MonthCount(AUGUST, total, total),
        previous=MonthCount(JULY, total_before, total_before),
    )


def page(
    *priorities: CategoryReport,
    month: MonthCount | None = MonthCount(AUGUST, 31, 31),  # noqa: B008 (frozen)
    previous: MonthCount | None = MonthCount(JULY, 31, 31),  # noqa: B008 (frozen)
    other: CategoryReport | None = None,
    without: Sequence[CategoryReport] = (),
    config: AnalysisConfig = MEASURED_CONFIG,
) -> Page:
    report = PriorityReport(month, previous, [], list(priorities), other, list(without))
    return Page(format_report(report, config))


def test_a_priority_has_its_numbers_trend_and_evidence() -> None:
    found = page(
        item(SERVICE, 11, TrendDirection.UP, percentage=35.48, previous=(3, 9.68)),
    )
    for expected in (
        "O que resolver primeiro em agosto de 2026",
        ORDER_NOTE,
        "Em agosto, o atendimento foi o assunto mais criticado: 11 de 31 avaliações.",
        "11 de 31 avaliações (35,5%)",
        "Em julho: 3 de 31 (9,7%)",
        "▲ Piorou: mais críticas do que em julho",
        "Mostrando 3 de 11",
        "Ver mais 8 avaliações",
        "Nota 2 de 5 · 05/08/2026",
        "Identificador: r0 · origem: google",
    ):
        assert expected in found.text
    assert "não aparece" not in found.text


SMALL = "mas a diferença é pequena e pode ser coincidência."


@pytest.mark.parametrize(
    ("current", "previous", "conclusion", "explanation"),
    [
        ((11, 31), (3, 31), "▲ Piorou: mais críticas do que em julho", ""),
        ((2, 30), (11, 31), "▼ Melhorou: menos críticas do que em julho", ""),
        (
            (4, 31),
            (8, 31),
            "Não dá para dizer que melhorou",
            f"Foram menos críticas do que em julho, {SMALL}",
        ),
        (
            (6, 30),
            (4, 31),
            "Não dá para dizer que piorou",
            f"Foram mais críticas do que em julho, {SMALL}",
        ),
        (
            (4, 31),
            (4, 31),
            "Sem mudança clara",
            "A parcela de críticas foi a mesma de julho, "
            "mas com poucas avaliações não dá para ter certeza.",
        ),
        # Twice the criticisms, in twice the reviews.
        ((10, 40), (5, 20), "Sem mudança clara", "A parcela de críticas foi a mesma de julho,"),
        # More criticisms, but a smaller percentage; then the opposite; then as many as before.
        (
            (6, 60),
            (5, 31),
            "Não dá para dizer que melhorou",
            f"A parcela de críticas foi menor do que em julho, {SMALL}",
        ),
        (
            (5, 21),
            (6, 40),
            "Não dá para dizer que piorou",
            f"A parcela de críticas foi maior do que em julho, {SMALL}",
        ),
        (
            (5, 25),
            (5, 40),
            "Não dá para dizer que piorou",
            f"A parcela de críticas foi maior do que em julho, {SMALL}",
        ),
        ((12, 200), (11, 31), "▼ Melhorou: a parcela de críticas foi menor do que em julho", ""),
        ((20, 31), (25, 200), "▲ Piorou: a parcela de críticas foi maior do que em julho", ""),
        ((4, 31), (4, 19), "— Sem comparação", "É preciso ter ao menos 20"),
    ],
)
def test_conclusion_comes_before_the_numbers_of_the_previous_month(
    current: tuple[int, int], previous: tuple[int, int], conclusion: str, explanation: str
) -> None:
    text = compared(current, previous).text
    assert text.index(conclusion) <= text.index(explanation or conclusion) < text.index("Em julho:")
    # Never more or fewer criticisms when the count went the other way.
    if current[0] <= previous[0]:
        assert "mais críticas do que" not in text
    if current[0] >= previous[0]:
        assert "menos críticas do que" not in text


@pytest.mark.parametrize("direction", TrendDirection)
def test_every_conclusion_has_the_same_emphasis(direction: TrendDirection) -> None:
    months = MonthCount(AUGUST, 31, 31), MonthCount(JULY, 31, 31)
    report = PriorityReport(*months, [], [item(FOOD, 4, direction)])
    html = format_report(report, MEASURED_CONFIG)
    conclusion = r'<p><span aria-hidden="true">[^<]+</span> <strong>[^<]+</strong></p>'
    assert len(re.findall(conclusion, html)) == 1


@pytest.mark.parametrize(
    ("priorities", "expected"),
    [
        (
            [item(FOOD, 5), item(SERVICE, 5), item(AspectCategory.DELIVERY, 2)],
            "Em agosto, a comida e o atendimento empataram como os assuntos mais criticados, "
            "cada um com 5 de 31 avaliações.",
        ),
        (
            [item(FOOD, 1), item(SERVICE, 1), item(AspectCategory.PRICE_VALUE, 1)],
            "Em agosto, a comida, o atendimento e o preço empataram",
        ),
        ([], "Em agosto, nenhuma avaliação analisada trouxe críticas."),
    ],
)
def test_opening_with_a_tie_or_without_criticism(
    priorities: list[CategoryReport], expected: str
) -> None:
    found = page(*priorities)
    assert expected in found.text
    assert (ORDER_NOTE in found.text) is bool(priorities)


def test_opening_with_only_other_criticisms() -> None:
    found = page(other=item(AspectCategory.OTHER, 2))
    assert "Em agosto, só houve críticas a assuntos variados." in found.text
    assert OTHER_NOTE in found.text
    assert "Mostrando 2 de 2" in found.text
    assert "details" not in found.tags


def test_other_criticisms_are_never_compared() -> None:
    other = item(AspectCategory.OTHER, 4, TrendDirection.UP, previous=(1, 3.2))
    found = page(other=other)
    assert "4 de 31 avaliações (12,9%)" in found.text
    assert OTHER_NOT_COMPARED_NOTE in found.text
    for absent in ("julho", "Piorou", "▲"):
        assert absent not in found.text


@pytest.mark.parametrize(
    ("reviews", "expected"),
    [
        (1, "Leia também a outra crítica: pode haver algo grave."),
        (4, "Leia também as 4 outras críticas: pode haver algo grave."),
    ],
)
def test_the_opening_is_followed_by_a_link_to_the_other_criticisms(
    reviews: int, expected: str
) -> None:
    found = page(item(FOOD, 5), other=item(AspectCategory.OTHER, reviews))
    assert f"5 de 31 avaliações.{expected}" in found.text
    assert found.values("href") == ["#outras-criticas", MEASUREMENT_URL]
    assert found.values("id") == ["outras-criticas"]
    assert "Leia também" not in page(item(FOOD, 5), other=item(AspectCategory.OTHER, 0)).text


def test_few_reviews_never_point_to_a_priority() -> None:
    found = page(item(FOOD, 1), month=MonthCount(AUGUST, 1, 1))
    assert "Poucas avaliações em agosto de 2026: só 1 analisada." in found.text
    assert "Em agosto, ainda não dá para apontar uma prioridade." in found.text
    assert "1 de 1 avaliação (12,9%)" in found.text
    assert "mais criticado:" not in found.text


@pytest.mark.parametrize(("analyzed", "warned"), [(19, True), (20, False)])
def test_few_reviews_stop_at_twenty(analyzed: int, warned: bool) -> None:
    found = page(item(FOOD, 4), month=MonthCount(AUGUST, analyzed, analyzed))
    assert ("Poucas avaliações" in found.text) is warned
    assert ("foi o assunto mais criticado" in found.text) is not warned


def test_reviews_without_analysis_are_said_in_both_months() -> None:
    found = page(
        item(FOOD, 5, previous=(1, 3.33)),
        month=MonthCount(AUGUST, 30, 28),
        previous=MonthCount(JULY, 31, 30),
    )
    assert "Sem análise em agosto de 2026: 2 de 30 avaliações. Elas ficam" in found.text
    assert "Sem análise em julho de 2026: 1 de 31 avaliações. Ela fica" in found.text
    assert "5 de 28 avaliações analisadas" in found.text
    assert "Em julho: 1 de 30 analisadas (3,3%)" in found.text


def test_a_month_without_analysis_or_reviews_shows_no_conclusion() -> None:
    nothing_analyzed = page(month=MonthCount(AUGUST, 8, 0))
    assert "Nenhuma avaliação de agosto de 2026 foi analisada." in nothing_analyzed.text
    assert "Sem análise em agosto de 2026: 8 de 8 avaliações." in nothing_analyzed.text
    empty = page(month=MonthCount(AUGUST))
    assert "Não há avaliações em agosto de 2026." in empty.text
    for found in (nothing_analyzed, empty):
        assert "trouxe críticas" not in found.text
        assert "Sem críticas neste mês" not in found.text
    assert "ainda não tem avaliações" in page(month=None, previous=None).text


def test_previous_month() -> None:
    january = MonthCount(Month(2027, 1), 31, 31)
    december = MonthCount(Month(2026, 12), 31, 31)
    found = page(item(FOOD, 4), month=january, previous=december)
    assert "Em dezembro de 2026: 0 de 31 (0,0%)" in found.text
    assert "Foram mais críticas do que em dezembro de 2026, mas" in found.text
    lost = item(FOOD, 4, previous=(0, None))
    assert (
        "Em julho: nenhuma avaliação analisada" in page(lost, previous=MonthCount(JULY, 3, 0)).text
    )
    assert "Em julho: nenhuma avaliação" in page(lost, previous=MonthCount(JULY)).text
    assert "Não há mês anterior." in page(lost, previous=None).text


def test_categories_without_criticism() -> None:
    gone = item(AspectCategory.DELIVERY, 0, TrendDirection.DOWN, percentage=0, previous=(9, 29.0))
    less = item(AspectCategory.PACKAGING, 0, percentage=0, previous=(1, 3.23))
    never = item(AspectCategory.PRICE_VALUE, 0, percentage=0)
    other = item(AspectCategory.OTHER, 0, percentage=0, previous=(6, 19.35))
    found = page(item(FOOD, 4), without=[gone, less, never], other=other)
    assert "Sem críticas neste mês" in found.text
    assert "Entrega · ▼ Melhorou · Em julho: 9 de 31 (29,0%)" in found.text
    assert "Não dá para dizer que melhorou · Em julho: 1 de 31 (3,2%)" in found.text
    assert "Sem mudança clara · Em julho: 0 de 31 (0,0%)" in found.text
    assert "Outras críticas" in found.text
    assert "19,4%" not in found.text
    assert OTHER_NOTE not in found.text


@pytest.mark.parametrize(
    ("reviews", "expected"),
    [
        (4, "Ver mais 1 avaliação"),
        (20, "Ver mais 17 avaliações"),
        (21, "Mais 1 avaliação não aparece aqui."),
        (1234, "Mais 1.214 avaliações não aparecem aqui."),
    ],
)
def test_says_how_many_reviews_are_hidden(reviews: int, expected: str) -> None:
    found = page(item(FOOD, reviews), month=MonthCount(AUGUST, 2000, 2000))
    assert expected in found.text
    assert ("não aparece" in found.text) is (reviews > 20)


def test_excerpt_appears_only_when_it_is_not_the_whole_text() -> None:
    whole = page(item(FOOD, 1, shown=[evidence(1, "Veio crua.\n", "Veio crua.")]))
    assert "Trecho" not in whole.text
    part = page(item(FOOD, 1, shown=[evidence(1, "Veio crua. Volto.", "Veio crua.")]))
    assert "Trecho: “Veio crua.”" in part.text


@pytest.mark.parametrize("text", MALICIOUS)
def test_untrusted_text_is_shown_and_never_active(text: str) -> None:
    def shown(value: str, excerpt: str) -> CategoryReport:
        source = Review(
            restaurant_id=RESTAURANT_ID,
            source_system=value,
            external_id=value,
            rating=2,
            content=value,
            reviewed_at=datetime(2026, 8, 5, tzinfo=UTC),
        )
        return item(FOOD, 1, shown=[CriticismEvidence(source, [excerpt])])

    hostile = PriorityReport(MonthCount(AUGUST, 31, 31), None, [], [shown(text, f"{text}!")])
    plain = PriorityReport(MonthCount(AUGUST, 31, 31), None, [], [shown("a", "b")])
    html = format_report(hostile, MEASURED_CONFIG)
    found, reference = Page(html), Page(format_report(plain, MEASURED_CONFIG))
    assert found.text.count(text) == 4  # text, excerpt, identifier and source
    assert found.tags == reference.tags
    assert found.attributes == reference.attributes
    assert not set("${}`\\") & set(html)


def test_no_technical_words_on_the_page() -> None:
    items = [
        item(category, 4, direction)
        for category, direction in zip(
            AspectCategory, [*TrendDirection, TrendDirection.UP, TrendDirection.DOWN], strict=True
        )
    ]
    found = page(*items[:-1], other=items[-1], without=items[:-1])
    for word in ("intervalo", "newcombe", "proporç", "utc", "other", *AspectCategory):
        assert word not in found.text.lower()


def test_month_label() -> None:
    assert month_label(MonthCount(AUGUST, 31, 8)) == "agosto de 2026 (31 avaliações)"
    assert month_label(MonthCount(Month(2026, 3), 1)) == "março de 2026 (1 avaliação)"


def test_numbers_of_the_measurement_are_the_ones_of_the_report() -> None:
    text = EVALS_REPORT.read_text(encoding="utf-8")
    model = re.search(r"\*\*Modelo:\*\* `(.+?)` \((.+?)\), prompt `(.+?)`", text)
    assert model is not None
    assert AnalysisConfig(model[2], model[1], model[3]) == MEASURED_CONFIG
    assert f"**Casos:** {MEASURED_REVIEWS} avaliações" in text
    service = re.search(r"\| atendimento: negativo \| [\d.]+% \((\d+)/(\d+)\)", text)
    assert service is not None
    assert (int(service[1]), int(service[2])) == (MEASURED_SERVICE_RIGHT, MEASURED_SERVICE_FOUND)


def test_numbers_of_the_measurement_only_with_the_configuration_measured() -> None:
    measured = page(item(FOOD, 4))
    assert "teste com 50 avaliações fictícias" in measured.text
    assert "6 das 9 críticas" in measured.text
    another = page(item(FOOD, 4), config=AnalysisConfig("gemini", "another-model", "v1"))
    assert "6 das 9" not in another.text
    assert "não é a que passou pelo nosso teste" in another.text
    for found in (measured, another):
        assert found.values("href") == [MEASUREMENT_URL]
        assert "são fixas, escritas por IA" in found.text


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (RestaurantNotFoundError(RESTAURANT_ID), "Este restaurante não existe mais"),
        (InvalidMonthError(), INVALID_MONTH_MESSAGE),
        (OSError("segredo"), REPORT_UNAVAILABLE_MESSAGE),
        (ValueError("segredo"), REPORT_UNAVAILABLE_MESSAGE),
    ],
)
def test_errors_never_show_details(error: Exception, expected: str) -> None:
    message = report_error_message(error)
    assert expected in message
    assert "segredo" not in message
