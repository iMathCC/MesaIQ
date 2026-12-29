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
OTHER_NOT_COMPARED_NOTE = (
    "Não comparamos com o mês anterior, porque os assuntos daqui mudam de um mês para o outro."
)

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
# U+FE0E asks for the plain symbol instead of an emoji.
_SYMBOLS = {
    TrendDirection.UP: "▲",
    TrendDirection.DOWN: "▼",
    TrendDirection.NO_CLEAR_CHANGE: "↕\ufe0e",
    TrendDirection.NOT_COMPARABLE: "—",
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
    other = report.other
    if other and other.reviews:
        parts.append(_link_to_other(other.reviews))
    if report.priorities:
        cards = "".join(_card(item, current, previous) for item in report.priorities)
        parts.append(f"<h3>Assuntos mais criticados</h3>{cards}")

    without = list(report.without_criticism)
    if other and other.reviews:
        # The heading can receive the focus, so that Tab goes on from it after the link.
        parts.append(
            f'<h3 id="outras-criticas" tabindex="-1">{_NAMES[AspectCategory.OTHER]}</h3>'
            f"<p>{OTHER_NOTE} {OTHER_NOT_COMPARED_NOTE}</p>"
            f'<div class="mq-box">{_total(other, current)}{_evidence(other)}</div>'
        )
    elif other:
        without.append(other)
    if without:
        items = "".join(_without_criticism(item, current, previous) for item in without)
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
            return f"{when}, só houve críticas a assuntos variados."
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


def _link_to_other(reviews: int) -> str:
    text = "a outra crítica" if reviews == 1 else f"as {_number(reviews)} outras críticas"
    return f'<p><a href="#outras-criticas">Leia também {text}</a>: pode haver algo grave.</p>'


def _card(item: CategoryReport, current: MonthCount, previous: MonthCount | None) -> str:
    """The conclusion comes before the numbers of the previous month.

    People who read the numbers first concluded by themselves that there was a change
    (evals/usability/REPORT.md).
    """
    conclusion, explanation = _trend(item, current, previous)
    return (
        f'<div class="mq-box"><h4>{_NAMES[item.category]}</h4>{_total(item, current)}'
        f"<p>{_marked(item, conclusion)}</p>"
        f"{f'<p>{explanation}</p>' if explanation else ''}"
        f"<p>{_before(item, current, previous)}</p>{_evidence(item)}</div>"
    )


def _total(item: CategoryReport, current: MonthCount) -> str:
    return (
        f'<p class="mq-value">{_share(item.reviews, current)} ({_percentage(item.percentage)})</p>'
    )


def _without_criticism(
    item: CategoryReport, current: MonthCount, previous: MonthCount | None
) -> str:
    """One line, with the conclusion only. The other criticisms are never compared."""
    name = f"<strong>{_NAMES[item.category]}</strong>"
    if item.category == AspectCategory.OTHER:
        return f"<li>{name}</li>"
    conclusion = _trend(item, current, previous)[0].partition(":")[0]
    return f"<li>{name} · {_marked(item, conclusion)} · {_before(item, current, previous)}</li>"


def _marked(item: CategoryReport, conclusion: str) -> str:
    symbol = _SYMBOLS[item.trend.direction]
    return f'<span aria-hidden="true">{symbol}</span> <strong>{conclusion}</strong>'


def _trend(
    item: CategoryReport, current: MonthCount, previous: MonthCount | None
) -> tuple[str, str]:
    """Conclusion and explanation.

    The comparison is of percentages. The number of criticisms may go the other way, when one
    month has more reviews, and then the sentence says what was compared.
    """
    difference = item.trend.difference
    if previous is None or difference is None:
        return "Sem comparação", (
            f"É preciso ter ao menos {MIN_ANALYZED} avaliações analisadas "
            "em cada um dos dois meses."
        )
    month = _previous_name(current, previous)
    if difference == 0:
        return "Sem mudança clara", (
            f"A parcela de críticas foi a mesma de {month}, "
            "mas com poucas avaliações não dá para ter certeza."
        )
    rose = difference > 0
    more = item.reviews - item.previous_reviews
    if more > 0 if rose else more < 0:
        change = f"{'mais' if rose else 'menos'} críticas do que em {month}"
        sentence = f"Foram {change}"
    else:
        change = f"a parcela de críticas foi {'maior' if rose else 'menor'} do que em {month}"
        sentence = change.capitalize()
    if item.trend.direction == TrendDirection.NO_CLEAR_CHANGE:
        return f"Não dá para dizer que {'piorou' if rose else 'melhorou'}", (
            f"{sentence}, mas a diferença é pequena e pode ser coincidência."
        )
    return f"{'Piorou' if rose else 'Melhorou'}: {change}", ""


def _previous_name(current: MonthCount, previous: MonthCount) -> str:
    """With the year only when it is another one."""
    if previous.month.year == current.month.year:
        return _MONTHS[previous.month.month - 1]
    return month_name(previous.month)


def _before(item: CategoryReport, current: MonthCount, previous: MonthCount | None) -> str:
    if previous is None:
        return "Não há mês anterior."
    when = _previous_name(current, previous)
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
