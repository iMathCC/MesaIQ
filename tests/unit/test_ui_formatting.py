"""The HTML of the page: what is shown, and that untrusted text is never active."""

from dataclasses import replace
from html.parser import HTMLParser

import pytest

from mesaiq.api.routes.answers import NO_DATA_MESSAGE, AnswerResponse
from mesaiq.application.dtos.analysis import StopReason
from mesaiq.application.dtos.answers import Answer, Claim, Coverage
from mesaiq.application.ports.embedding_provider import EmbeddingProviderError
from mesaiq.application.ports.llm_provider import (
    LLMInvalidResponseError,
    LLMProviderError,
    LLMRefusedError,
    LLMTimeoutError,
)
from mesaiq.application.services.citation_verifier import UngroundedAnswerError
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.domain.exceptions import EmptyFieldError, FieldTooLongError, InvalidCharacterError
from mesaiq.presentation.formatting import (
    UNEXPECTED_MESSAGE,
    error_message,
    format_answer,
    format_error,
    format_sources,
)
from tests.ui_samples import AVERAGE, MALICIOUS, RESTAURANT_ID, answer, review


class Page(HTMLParser):
    """Reads HTML as a browser would: elements, attributes and visible text."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.tags: set[str] = set()
        self.attributes: list[tuple[str, str]] = []
        self.text = ""
        self.feed(html)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)
        self.attributes += [(name, value or "") for name, value in attrs]

    def handle_data(self, data: str) -> None:
        self.text += data

    def values(self, name: str) -> list[str]:
        return [value for key, value in self.attributes if key == name]


def _pages(result: Answer) -> tuple[Page, Page]:
    response = AnswerResponse.from_dto(result)
    return Page(format_answer(response)), Page(format_sources(response))


def test_claims_link_to_the_reviews_they_cite() -> None:
    cold, slow = review("Chegou fria.", "r1"), review("Demorou.\nMuito.", "r2")
    left, right = _pages(
        answer(Claim("Há queixas.", [cold, slow], []), Claim("Uma é de demora.", [slow], []))
    )
    assert left.values("href") == ["#avaliacao-1", "#avaliacao-2", "#avaliacao-2"]
    assert left.values("id") == ["afirmacao-1", "afirmacao-2"]
    assert right.values("id") == ["avaliacao-1", "avaliacao-2"]  # each review only once
    assert right.values("href") == ["#afirmacao-1", "#afirmacao-1", "#afirmacao-2"]
    for expected in (
        "nota 2 de 5",
        "05/08/2026",
        "Demorou.\nMuito.",
        "Identificador: r2 · origem: google",
    ):
        assert expected in right.text


def test_metrics_show_value_period_and_reviews_counted() -> None:
    left, right = _pages(answer(Claim("A média foi 2,77.", [], [AVERAGE])))
    assert left.values("href") == ["#numero-1"]
    assert right.values("id") == ["numero-1"]
    for expected in ("Nota média", "2,77", "de 01/08/2026 a 31/08/2026", "31 avaliações na conta"):
        assert expected in right.text


def test_no_data_shows_the_fixed_text_and_no_source() -> None:
    left, right = _pages(answer())
    assert left.text == NO_DATA_MESSAGE
    assert "mq-box mq-no-data" in left.values("class")
    assert (right.tags, right.text) == ({"p"}, "Nenhuma fonte para mostrar.")


@pytest.mark.parametrize("claims", [[], [Claim("Boa.", [review("Boa.")], [])]])
def test_warnings_of_an_incomplete_answer(claims: list[Claim]) -> None:
    left, _ = _pages(answer(*claims, coverage=Coverage(31, 4, 3), analysis=True, vectors=True))
    assert "Resposta incompleta: 4 de 31 avaliações" in left.text
    assert "Resposta incompleta: 3 de 31 avaliações" in left.text


def test_warnings_of_the_check_of_the_meaning() -> None:
    good = answer(Claim("Boa.", [review("Boa.")], []))
    left, _ = _pages(replace(good, unsupported_claims=2))
    assert "Resposta incompleta: 2 afirmações foram retiradas" in left.text
    # Nothing is missing in this case: the warning must not say so.
    left, _ = _pages(replace(good, support_check_failed=True))
    assert "O sentido das afirmações não foi conferido." in left.text
    assert "incompleta" not in left.text


@pytest.mark.parametrize("text", MALICIOUS)
def test_untrusted_text_is_shown_and_never_active(text: str) -> None:
    source = review(text, external_id=text, source_system=text)
    result = answer(Claim(text, [source], [AVERAGE]))
    plain = answer(Claim("a", [review("a")], [AVERAGE]))
    for page, reference in zip(_pages(result), _pages(plain), strict=True):
        assert text in page.text  # exactly as it was written
        assert page.tags == reference.tags
        assert page.attributes == reference.attributes
    response = AnswerResponse.from_dto(result)
    for html in (format_answer(response), format_sources(response), format_error(text)):
        assert not set("${}`\\") & set(html)  # nothing for the templates of gr.HTML


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (LLMRefusedError("segredo", StopReason.QUOTA_EXCEEDED), "A cota do Gemini acabou"),
        (LLMRefusedError("segredo", StopReason.INVALID_CREDENTIALS), "não aceitou a chave"),
        (LLMInvalidResponseError("segredo"), "recusada por inteiro"),
        (UngroundedAnswerError("segredo"), "recusada por inteiro"),
        (LLMTimeoutError("segredo"), "demorou demais"),
        (LLMProviderError("segredo"), "fora do ar ou sobrecarregado"),
        (EmbeddingProviderError("segredo"), "modelo local de busca"),
        (RestaurantNotFoundError(RESTAURANT_ID), "não existe mais"),
        (EmptyFieldError("segredo"), "Escreva uma pergunta"),
        (FieldTooLongError("segredo", 500, 501), "no máximo 500 caracteres"),
        (InvalidCharacterError("segredo"), "caractere inválido"),
        (RuntimeError("segredo"), UNEXPECTED_MESSAGE),
    ],
)
def test_each_error_has_its_own_message_without_details(error: Exception, expected: str) -> None:
    message = error_message(error)
    assert expected in message
    assert "segredo" not in message
    assert str(RESTAURANT_ID) not in message
