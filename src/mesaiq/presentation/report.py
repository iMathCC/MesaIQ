"""Turn the monthly report into the HTML of the page. Pure functions, without Gradio.

Every sentence is fixed. The texts of the customers are untrusted and go through ``escape``.
"""

from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.priorities import (
    CategoryReport,
    CriticismEvidence,
    MonthCount,
    PriorityReport,
)
from mesaiq.application.services.trend import MIN_ANALYZED, TrendDirection
from mesaiq.application.use_cases.get_priorities import DEFAULT_EVIDENCE_LIMIT
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.enums import AspectCategory
from mesaiq.domain.exceptions import InvalidMonthError
from mesaiq.domain.month import Month
from mesaiq.presentation.formatting import error_message, escape

REPORT_UNAVAILABLE_MESSAGE = (
    "Não foi possível abrir o relatório. Confira se o banco está no ar e recarregue a página."
)
INVALID_MONTH_MESSAGE = "Este mês não é válido. Escolha um mês da lista."
ORDER_NOTE = "A ordem mostra o que aparece mais, não o que é mais grave."
OTHER_NOTE = "Assuntos variados, fora da ordem. Leia também: pode haver algo grave aqui."

# The configuration of evals/REPORT.md, and what it says. A test compares both.
MEASURED_CONFIG = AnalysisConfig("gemini", "gemini-3.5-flash-lite", "v1")
MEASURED_REVIEWS = 50
MEASURED_SERVICE_RIGHT, MEASURED_SERVICE_FOUND = 6, 9
MEASUREMENT_URL = "https://github.com/iMathCC/MesaIQ/blob/main/evals/REPORT.md"

_MONTHS = (
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)
_NAMES = {
    AspectCategory.FOOD_QUALITY: "Comida",
    AspectCategory.DELIVERY: "Entrega",
    AspectCategory.PACKAGING: "Embalagem",
    AspectCategory.CUSTOMER_SERVICE: "Atendimento",
    AspectCategory.PRICE_VALUE: "Preço",
    AspectCategory.OTHER: "Outras críticas",
}
_WITH_ARTICLE = {
    AspectCategory.FOOD_QUALITY: "a comida",
    AspectCategory.DELIVERY: "a entrega",
    AspectCategory.PACKAGING: "a embalagem",
    AspectCategory.CUSTOMER_SERVICE: "o atendimento",
    AspectCategory.PRICE_VALUE: "o preço",
}
# Symbol, text and explanation. U+FE0E asks for the plain symbol instead of an emoji.
_TRENDS = {
    TrendDirection.UP: ("▲", "Subiu", ""),
    TrendDirection.DOWN: ("▼", "Caiu", ""),
    TrendDirection.NO_CLEAR_CHANGE: (
        "↕\ufe0e",
        "Sem mudança clara",
        "As avaliações não bastam para dizer se aumentou ou diminuiu.",
    ),
    TrendDirection.NOT_COMPARABLE: (
        "—",
        "Sem comparação",
        f"É preciso ter ao menos {MIN_ANALYZED} avaliações analisadas em cada um dos dois meses.",
    ),
}


def month_name(month: Month) -> str:
    """For example, "agosto de 2026"."""
    return f"{_MONTHS[month.month - 1]} de {month.year}"


def month_label(count: MonthCount) -> str:
    """The month in the list, with its total of reviews."""
    return f"{month_name(count.month)} ({_reviews(count.reviews)})"


def report_error_message(error: Exception) -> str:
    """Explain an error to the reader, without any detail of it."""
    match error:
        case RestaurantNotFoundError():
            return error_message(error)
        case InvalidMonthError():
            return INVALID_MONTH_MESSAGE
        case _:
            return REPORT_UNAVAILABLE_MESSAGE


def format_report(report: PriorityReport, config: AnalysisConfig) -> str:
    """The whole report, from the warnings to how far to trust it."""
    current, previous = report.month, report.previous_month
    if current is None:
        return _title("O que resolver primeiro") + _warning(
            "Este restaurante ainda não tem avaliações."
        )
    parts = [_title(f"O que resolver primeiro em {month_name(current.month)}")]
    if report.priorities:
        parts.append(f"<p>{ORDER_NOTE}</p>")
    parts += [_warning(text) for text in _warnings(current, previous)]
    if current.analyzed:
        parts.append(f'<p class="mq-opening">{_opening(report, current)}</p>')
    if report.priorities:
        cards = "".join(_card(item, current, previous) for item in report.priorities)
        parts.append(f"<h3>Assuntos mais criticados</h3>{cards}")

    without = list(report.without_criticism)
    if report.other and report.other.reviews:
        parts.append(
            f"<h3>{_NAMES[AspectCategory.OTHER]}</h3><p>{OTHER_NOTE}</p>"
            f'<div class="mq-box">{_details(report.other, current, previous)}</div>'
        )
    elif report.other:
        without.append(report.other)
    if without:
        items = "".join(
            f"<li><strong>{_NAMES[item.category]}</strong> · {_before(item, current, previous)} · "
            f"{_trend(item.trend.direction)}</li>"
            for item in without
        )
        parts.append(f'<h3>Sem críticas neste mês</h3><ul class="mq-list">{items}</ul>')
    return "".join(parts) + _trust(config)


def _title(text: str) -> str:
    return f"<h2>{text}</h2>"


def _warning(text: str) -> str:
    return f'<div class="mq-box mq-warning" role="note">{text}</div>'


def _number(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _reviews(count: int) -> str:
    return "1 avaliação" if count == 1 else f"{_number(count)} avaliações"


def _share(count: int, month: MonthCount) -> str:
    """For example, "1 de 31 avaliações". Says when the total has only a part of the month."""
    text = f"{_number(count)} de {_reviews(month.analyzed)}"
    if not month.without_analysis:
        return text
    return f"{text} {'analisada' if month.analyzed == 1 else 'analisadas'}"


def _percentage(value: float) -> str:
    return f"{value:.1f}%".replace(".", ",")


def _warnings(current: MonthCount, previous: MonthCount | None) -> list[str]:
    """The warnings of the use case, from the same numbers, with the name of the month."""
    name = month_name(current.month)
    warnings = []
    if not current.reviews:
        warnings.append(f"Não há avaliações em {name}.")
    elif not current.analyzed:
        warnings.append(f"Nenhuma avaliação de {name} foi analisada. Ainda não há o que mostrar.")
    elif current.analyzed < MIN_ANALYZED:
        analyzed = "1 analisada" if current.analyzed == 1 else f"{current.analyzed} analisadas"
        warnings.append(
            f"Poucas avaliações em {name}: só {analyzed}. "
            f"Com menos de {MIN_ANALYZED}, não dá para definir prioridades."
        )
    for count in (current, previous):
        if count and count.without_analysis:
            total = f"{_number(count.without_analysis)} de {_reviews(count.reviews)}"
            consequence = (
                "Ela fica fora da conta e pode ter críticas."
                if count.without_analysis == 1
                else "Elas ficam fora da conta e podem ter críticas."
            )
            warnings.append(f"Sem análise em {month_name(count.month)}: {total}. {consequence}")
    return warnings


def _opening(report: PriorityReport, current: MonthCount) -> str:
    when = f"Em {_MONTHS[current.month.month - 1]}"
    if current.analyzed < MIN_ANALYZED:
        return f"{when}, ainda não dá para apontar uma prioridade."
    if not report.priorities:
        if report.other and report.other.reviews:
            return f"{when}, só houve críticas a assuntos variados. Veja em Outras críticas."
        return f"{when}, nenhuma avaliação analisada trouxe críticas."
    share = _share(report.priorities[0].reviews, current)
    first = [
        _WITH_ARTICLE[item.category]
        for item in report.priorities
        if item.reviews == report.priorities[0].reviews
    ]
    if len(first) == 1:
        return f"{when}, {first[0]} foi o assunto mais criticado: {share}."
    names = f"{', '.join(first[:-1])} e {first[-1]}"
    return f"{when}, {names} empataram como os assuntos mais criticados, cada um com {share}."


def _card(item: CategoryReport, current: MonthCount, previous: MonthCount | None) -> str:
    return (
        f'<div class="mq-box"><h4>{_NAMES[item.category]}</h4>'
        f"{_details(item, current, previous)}</div>"
    )


def _details(item: CategoryReport, current: MonthCount, previous: MonthCount | None) -> str:
    """Numbers, trend and evidence, the same for a priority and for the other criticisms."""
    explanation = _TRENDS[item.trend.direction][2]
    return (
        f'<p class="mq-value">{_share(item.reviews, current)} ({_percentage(item.percentage)})</p>'
        f"<p>{_before(item, current, previous)}</p>"
        f"<p>{_trend(item.trend.direction)}"
        f"{f' <span>{explanation}</span>' if explanation else ''}</p>"
        f"{_evidence(item)}"
    )


def _trend(direction: TrendDirection) -> str:
    symbol, label, _ = _TRENDS[direction]
    return f'<span aria-hidden="true">{symbol}</span> <strong>{label}</strong>'


def _before(item: CategoryReport, current: MonthCount, previous: MonthCount | None) -> str:
    if previous is None:
        return "Não há mês anterior."
    same_year = previous.month.year == current.month.year
    when = _MONTHS[previous.month.month - 1] if same_year else month_name(previous.month)
    if not previous.reviews:
        return f"Em {when}: nenhuma avaliação"
    if item.previous_percentage is None:
        return f"Em {when}: nenhuma avaliação analisada"
    share = f"{_number(item.previous_reviews)} de {_number(previous.analyzed)}"
    if previous.without_analysis:
        share += " analisada" if previous.analyzed == 1 else " analisadas"
    return f"Em {when}: {share} ({_percentage(item.previous_percentage)})"


def _evidence(item: CategoryReport) -> str:
    """The first reviews in sight, and the others that were read inside <details>."""
    visible = item.evidence[:DEFAULT_EVIDENCE_LIMIT]
    more = item.evidence[DEFAULT_EVIDENCE_LIMIT:]
    html = (
        f'<p class="mq-details">Mostrando {len(visible)} de {_number(item.reviews)}</p>'
        f"{''.join(map(_review, visible))}"
    )
    if not more:
        return html
    hidden = item.reviews - len(item.evidence)
    left_out = ""
    if hidden:
        verb = "não aparece" if hidden == 1 else "não aparecem"
        left_out = f"<p>Mais {_reviews(hidden)} {verb} aqui.</p>"
    return (
        f"{html}<details><summary>Ver mais {_reviews(len(more))}</summary>"
        f"{''.join(map(_review, more))}{left_out}</details>"
    )


def _review(evidence: CriticismEvidence) -> str:
    review = evidence.review
    text = review.content.strip()
    excerpts = "".join(
        f"<p>Trecho: “{escape(excerpt)}”</p>"
        for excerpt in evidence.excerpts
        if excerpt.strip() != text
    )
    day = review.reviewed_at
    return (
        f'<div class="mq-evidence"><p>Nota {review.rating} de 5 · '
        f"{day.day:02d}/{day.month:02d}/{day.year}</p>"
        f'<blockquote class="mq-review">{escape(review.content)}</blockquote>{excerpts}'
        f'<p class="mq-details">Identificador: {escape(review.external_id)} · '
        f"origem: {escape(review.source_system)}</p></div>"
    )


def _trust(config: AnalysisConfig) -> str:
    """How far to trust the report. The numbers belong to one configuration only."""
    if config == MEASURED_CONFIG:
        test = (
            f"Em um teste com {MEASURED_REVIEWS} avaliações fictícias, por exemplo, "
            f"{MEASURED_SERVICE_RIGHT} das {MEASURED_SERVICE_FOUND} críticas que ela apontou "
            "no atendimento estavam certas."
        )
    else:
        test = "A IA em uso agora não é a que passou pelo nosso teste."
    return (
        '<h3>Quanto confiar neste relatório</h3><ul class="mq-list">'
        "<li>A conta é exata, mas a IA que separa as críticas por assunto pode errar.</li>"
        f'<li>{test} <a href="{MEASUREMENT_URL}" target="_blank" rel="noopener noreferrer">'
        "Veja a medição no GitHub</a>.</li>"
        "<li>As análises desta demonstração são fixas, escritas por IA, "
        "e não vieram desse teste.</li>"
        "<li>Alguma mudança pode ser coincidência, e o relatório não explica a causa.</li></ul>"
    )
