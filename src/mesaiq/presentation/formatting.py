"""Turn an answer or an error into the HTML of the page. Pure functions, without Gradio.

Reviews, restaurant data and the text of the model are untrusted: everything that is not a
constant of this module goes through ``escape``.
"""

import html
from uuid import UUID

from mesaiq.api.routes.answers import (
    AnswerResponse,
    CitedMetricResponse,
    CitedReviewResponse,
    ClaimResponse,
)
from mesaiq.application.dtos.analysis import StopReason
from mesaiq.application.dtos.answers import SUPPORT_NOT_CHECKED_WARNING, AnswerStatus
from mesaiq.application.ports.embedding_provider import EmbeddingProviderError
from mesaiq.application.ports.llm_provider import (
    LLMInvalidResponseError,
    LLMProviderError,
    LLMRefusedError,
    LLMTimeoutError,
)
from mesaiq.application.services.question import MAX_QUESTION_LENGTH
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.exceptions import DomainException, EmptyFieldError, FieldTooLongError

NO_KEY_MESSAGE = (
    "Falta a chave do Gemini. Defina MESAIQ_GEMINI_API_KEY no arquivo .env e reinicie o MesaIQ."
)
NO_RESTAURANT_CHOSEN_MESSAGE = "Escolha um restaurante."
NO_RESTAURANTS_MESSAGE = "Nenhum restaurante cadastrado."
RESTAURANTS_UNAVAILABLE_MESSAGE = (
    "Não foi possível ler os restaurantes. Confira se o banco está no ar e recarregue a página."
)
NO_ANSWER_YET_MESSAGE = "A resposta aparece aqui."
NO_SOURCES_YET_MESSAGE = "As fontes aparecem aqui."
NO_SOURCES_MESSAGE = "Nenhuma fonte para mostrar."
UNEXPECTED_MESSAGE = "Algo deu errado ao responder. Tente de novo."

# Gradio puts the value inside a JavaScript and Handlebars template. It is not evaluated
# today, but these characters are written as entities so that this never depends on it.
_TEMPLATE_CHARACTERS = str.maketrans({char: f"&#{ord(char)};" for char in "${}`\\"})


def escape(text: str) -> str:
    """Make untrusted text safe to show, exactly as it was written."""
    return html.escape(text).translate(_TEMPLATE_CHARACTERS)


def error_message(error: Exception) -> str:
    """Explain an error to the reader, without any detail of it."""
    match error:
        case LLMRefusedError(reason=StopReason.QUOTA_EXCEEDED):
            return "A cota do Gemini acabou. Espere um pouco e tente de novo."
        case LLMRefusedError(reason=StopReason.INVALID_CREDENTIALS):
            return "O Gemini não aceitou a chave. Confira MESAIQ_GEMINI_API_KEY no arquivo .env."
        case LLMInvalidResponseError():
            return (
                "A resposta do modelo não passou na conferência e foi recusada por inteiro. "
                "Tente de novo ou escreva a pergunta de outro jeito."
            )
        case LLMTimeoutError():
            return "A resposta demorou demais e foi interrompida. Tente de novo."
        case LLMProviderError():
            return (
                "O Gemini está fora do ar ou sobrecarregado agora. "
                "Espere um minuto e tente de novo."
            )
        case EmbeddingProviderError():
            return "O modelo local de busca está indisponível. Tente de novo mais tarde."
        case RestaurantNotFoundError():
            return "Este restaurante não existe mais. Recarregue a página."
        case EmptyFieldError():
            return "Escreva uma pergunta."
        case FieldTooLongError():
            return f"A pergunta pode ter no máximo {MAX_QUESTION_LENGTH} caracteres."
        case DomainException():
            return "A pergunta tem um caractere inválido."
        case _:
            return UNEXPECTED_MESSAGE


def format_error(message: str) -> str:
    """Show an error or a request to the reader."""
    return f'<div class="mq-box mq-error" role="alert">{escape(message)}</div>'


def format_hint(message: str) -> str:
    """Discreet text for an area that has nothing to show."""
    return f'<p class="mq-hint">{escape(message)}</p>'


def format_loading() -> str:
    """Show that the answer is on its way."""
    return '<div class="mq-box" role="status">Consultando as avaliações…</div>'


def format_answer(answer: AnswerResponse) -> str:
    """Left side: warnings and numbered statements, or the fixed text when there is no data."""
    warnings = "".join(
        f'<div class="mq-box mq-warning" role="note">{escape(_label_warning(text))}</div>'
        for text in answer.warnings
    )
    if answer.status == AnswerStatus.NO_DATA:
        return (
            f'<div class="mq-box mq-no-data" role="status">{escape(answer.message or "")}</div>'
            f"{warnings}"
        )
    links = _source_links(answer)
    claims = "".join(
        f'<li id="afirmacao-{number}"><p>{escape(claim.text)}</p>'
        f'<p class="mq-details">Fontes: '
        f"{', '.join(_links_of(claim, links))}</p></li>"
        for number, claim in enumerate(answer.claims, start=1)
    )
    return f'{warnings}<ol class="mq-claims">{claims}</ol>'


def _label_warning(text: str) -> str:
    # Nothing is missing when the meaning was not checked.
    return text if text == SUPPORT_NOT_CHECKED_WARNING else f"Resposta incompleta: {text}"


def format_sources(answer: AnswerResponse) -> str:
    """Right side: the cited numbers and reviews, or that there is none."""
    if not answer.metrics and not answer.reviews:
        return format_hint(NO_SOURCES_MESSAGE)
    metrics = "".join(
        _metric_card(number, metric, _cited_by(answer, metric.id))
        for number, metric in enumerate(answer.metrics, start=1)
    )
    reviews = "".join(
        _review_card(number, review, _cited_by(answer, review.id))
        for number, review in enumerate(answer.reviews, start=1)
    )
    return _section("Números", metrics) + _section("Avaliações citadas", reviews)


def _source_links(answer: AnswerResponse) -> dict[str | UUID, str]:
    """A link to the card of each source, by its identifier."""
    links: dict[str | UUID, str] = {}
    for number, metric in enumerate(answer.metrics, start=1):
        links[metric.id] = f'<a href="#numero-{number}">Número {number}</a>'
    for number, review in enumerate(answer.reviews, start=1):
        links[review.id] = f'<a href="#avaliacao-{number}">Avaliação {number}</a>'
    return links


def _links_of(claim: ClaimResponse, links: dict[str | UUID, str]) -> list[str]:
    return [links[key] for key in claim.metric_ids] + [links[key] for key in claim.review_ids]


def _cited_by(answer: AnswerResponse, source: str | UUID) -> str:
    """Links back to the statements that cite a source."""
    return ", ".join(
        f'<a href="#afirmacao-{number}">afirmação {number}</a>'
        for number, claim in enumerate(answer.claims, start=1)
        if source in claim.metric_ids or source in claim.review_ids
    )


def _section(title: str, cards: str) -> str:
    return f"<h3>{title}</h3>{cards}" if cards else ""


def _metric_card(number: int, metric: CitedMetricResponse, cited_by: str) -> str:
    counted = metric.reviews_counted
    reviews = "1 avaliação" if counted == 1 else f"{counted} avaliações"
    return (
        f'<div class="mq-box" id="numero-{number}">'
        f"<p><strong>Número {number}</strong> · {escape(metric.label)}: "
        f'<strong class="mq-value">{escape(metric.display_value)}</strong></p>'
        f'<p class="mq-details">Período: {escape(metric.period)} · {reviews} na conta · '
        f"usado em: {cited_by}</p></div>"
    )


def _review_card(number: int, review: CitedReviewResponse, cited_by: str) -> str:
    return (
        f'<div class="mq-box" id="avaliacao-{number}">'
        f"<p><strong>Avaliação {number}</strong> · nota {review.rating} de 5 · "
        f"{review.reviewed_at:%d/%m/%Y}</p>"
        f'<blockquote class="mq-review">{escape(review.content)}</blockquote>'
        f'<p class="mq-details">Identificador: {escape(review.external_id)} · '
        f"origem: {escape(review.source_system)} · usada em: {cited_by}</p></div>"
    )
