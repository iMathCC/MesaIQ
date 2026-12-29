"""The page through the same HTTP calls as the browser (no database, no model)."""

import json
import logging
import sys
from collections.abc import Callable, Iterator
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from mesaiq.api.dependencies import build_answer_question_use_case
from mesaiq.api.routes.answers import NO_DATA_MESSAGE
from mesaiq.application.dtos.analysis import AnalysisConfig, StopReason
from mesaiq.application.dtos.priorities import MonthCount, PriorityReport
from mesaiq.application.dtos.restaurants import RestaurantPage
from mesaiq.application.ports.llm_provider import LLMRefusedError
from mesaiq.application.use_cases.answer_question import AnswerQuestionUseCase
from mesaiq.application.use_cases.get_priorities import MAX_EVIDENCE_LIMIT
from mesaiq.application.use_cases.import_reviews import RestaurantNotFoundError
from mesaiq.application.use_cases.list_restaurants import ListRestaurantsUseCase
from mesaiq.config import Settings
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.domain.month import Month
from mesaiq.main import create_app
from mesaiq.presentation.formatting import (
    NO_KEY_MESSAGE,
    NO_RESTAURANT_CHOSEN_MESSAGE,
    RESTAURANTS_UNAVAILABLE_MESSAGE,
    UNEXPECTED_MESSAGE,
)
from mesaiq.presentation.report import (
    INVALID_MONTH_MESSAGE,
    MEASURED_CONFIG,
    REPORT_UNAVAILABLE_MESSAGE,
)
from tests.answer_fakes import ScriptedProvider
from tests.embedding_fakes import FakeEmbeddingProvider
from tests.integration.test_semantic_search_api import RESTAURANT, _uow

QUESTION = "segredo: a pizza chega fria?"
ASK: list[Any] = [str(RESTAURANT.id), QUESTION]
METRICS: tuple[str, dict[str, Any]] = ("get_review_metrics", {})
# After the first message, Gradio sends only what changed in each component.
BUTTON_IS_BACK = "['replace', ['interactive'], True]"
CLOSED = [
    ("GET", "/config"),
    ("GET", "/docs"),
    ("GET", "/openapi.json"),
    ("GET", "/monitoring"),
    ("GET", "/manifest.json"),
    ("GET", "/static/img/logo.svg"),
    ("GET", "/gradio_api/info"),
    ("GET", "/gradio_api/openapi.json"),
    ("GET", "/gradio_api/runs"),
    ("GET", "/gradio_api/heartbeat/x"),
    ("GET", "/gradio_api/file=/etc/hostname"),
    ("GET", "/gradio_api/proxy=https://x.hf.space/"),
    ("GET", "/gradio_api/queue/join"),
    ("POST", "/gradio_api/upload"),
    ("POST", "/gradio_api/run/ask"),
    ("POST", "/gradio_api/api/ask"),
    ("POST", "/gradio_api/call/ask"),
    ("POST", "/gradio_api/call/v2/ask"),
    ("POST", "/gradio_api/component_server"),
    ("POST", "/gradio_api/cancel"),
    ("POST", "/login"),
]


def _use_case(provider: Any) -> AnswerQuestionUseCase:
    config = AnalysisConfig("fake", "m1", "v1")
    return AnswerQuestionUseCase(_uow, provider, FakeEmbeddingProvider(), config)


class Reports:
    """Both use cases of the report. August is the month chosen by default."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.asked: list[tuple[UUID, Month | None, int]] = []

    async def execute(self, *, restaurant_id: UUID, **options: Any) -> Any:
        if self.error:
            raise self.error
        if not options:
            return [MonthCount(Month(2026, 9), 1), MonthCount(Month(2026, 8), 31, 31)]
        month = options["month"]
        self.asked.append((restaurant_id, month, options["evidence_limit"]))
        return PriorityReport(MonthCount(month or Month(2026, 8), 31, 31))


@pytest.fixture
def open_page() -> Iterator[Callable[..., TestClient]]:
    """Serve the page with the given use cases."""
    app_module = pytest.importorskip("mesaiq.presentation.app", exc_type=ModuleNotFoundError)
    clients: list[TestClient] = []

    def start(
        get_answer: Callable[[], Any],
        get_list: Callable[[], Any] | None = None,
        reports: Reports | None = None,
    ) -> Any:
        found = reports or Reports()
        app = FastAPI()
        app_module.mount_ui(
            app,
            get_list or (lambda: ListRestaurantsUseCase(_uow)),
            get_answer,
            lambda: found,
            lambda: found,
            MEASURED_CONFIG,
        )
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client

    yield start
    for client in clients:
        client.__exit__(None, None, None)


def _events(client: TestClient) -> dict[str, int]:
    """Index of the events that run on the server, read from the page itself."""
    html = client.get("/app/").text
    config, _ = json.JSONDecoder().raw_decode(html.split("window.gradio_config = ")[1])
    found = [event for event in config["dependencies"] if event["backend_fn"]]
    # The report is asked for when the page opens and by each of the two lists.
    assert len(found) == 5
    names = {(0, 3): "load", (2, 1): "report", (2, 4): "ask"}
    return {names[len(e["inputs"]), len(e["outputs"])]: e["id"] for e in found}


def _run(client: TestClient, event: str, data: list[Any]) -> list[list[Any]]:
    """Return what the page receives, message by message."""
    session = {"session_hash": "s1"}
    body = {"data": data, "fn_index": _events(client)[event], **session}
    assert client.post("/app/gradio_api/queue/join", json=body).status_code == 200
    stream = client.get("/app/gradio_api/queue/data", params=session).text
    messages = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith("data: ")]
    done = [m for m in messages if m["msg"] in ("process_generating", "process_completed")]
    assert all(message["success"] for message in done)
    return [message["output"]["data"] for message in done]


def test_the_page_blocks_the_button_while_it_answers(open_page: Callable[..., TestClient]) -> None:
    provider = ScriptedProvider([("search_reviews", {"query": "x"})])
    first, *_, last = _run(open_page(lambda: _use_case(provider)), "ask", ASK)
    assert "Consultando" in first[0]
    assert first[1] == ""  # the sources of the previous question are gone
    assert first[2]["interactive"] is False
    assert NO_DATA_MESSAGE in str(last)
    assert provider.questions == [QUESTION]


@pytest.mark.parametrize(
    ("claim", "expected"),
    [
        ({"text": "São 0 avaliações.", "metric_ids": ["q1.reviews"]}, 'id="numero-1"'),
        ({"text": "São 7 avaliações.", "metric_ids": ["q1.reviews"]}, "recusada por inteiro"),
        ({"text": "Chegou fria.", "review_ids": [str(UUID(int=9))]}, "recusada por inteiro"),
    ],
)
def test_sources_and_numbers_are_verified(
    open_page: Callable[..., TestClient], claim: dict[str, Any], expected: str
) -> None:
    provider = ScriptedProvider([METRICS], {"status": "answered", "claims": [claim]})
    received = str(_run(open_page(lambda: _use_case(provider)), "ask", ASK))
    assert expected in received
    assert (claim["text"] in received) is (expected == 'id="numero-1"')


def test_the_button_comes_back_after_an_error(
    open_page: Callable[..., TestClient],
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG)

    async def out_of_quota() -> None:
        raise LLMRefusedError("detalhe", StopReason.QUOTA_EXCEEDED)

    client = open_page(lambda: _use_case(ScriptedProvider([], during_choice=out_of_quota)))
    received = str(_run(client, "ask", ASK))
    assert "A cota do Gemini acabou" in received
    assert BUTTON_IS_BACK in received
    output = capfd.readouterr()
    for text in (caplog.text, output.out, output.err):
        assert "segredo" not in text
        assert "Traceback" not in text
    assert "detalhe" not in received


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ([None, QUESTION], NO_RESTAURANT_CHOSEN_MESSAGE),
        ([str(UUID(int=9)), QUESTION], "Este restaurante não existe mais"),
        ([str(RESTAURANT.id), "  "], "Escreva uma pergunta"),
        ([str(RESTAURANT.id), "a" * 501], "no máximo 500 caracteres"),
        (["segredo", QUESTION], UNEXPECTED_MESSAGE),
        ([["x"], {"segredo": 1}], UNEXPECTED_MESSAGE),
    ],
)
def test_invalid_requests_never_reach_the_model(
    open_page: Callable[..., TestClient], data: list[Any], expected: str
) -> None:
    provider = ScriptedProvider([])
    received = str(_run(open_page(lambda: _use_case(provider)), "ask", data))
    assert expected in received
    assert "segredo" not in received
    assert provider.questions == []


def test_without_a_key(open_page: Callable[..., TestClient]) -> None:
    assert NO_KEY_MESSAGE in str(_run(open_page(lambda: None), "ask", ASK))


def test_lists_the_restaurants_and_chooses_the_first(open_page: Callable[..., TestClient]) -> None:
    others = [Restaurant(name=f"Outro {number}") for number in range(2)]
    everyone = [RESTAURANT, *others]

    class ThreeRestaurants:
        async def execute(self, *, limit: int, offset: int) -> RestaurantPage:
            return RestaurantPage(everyone[offset : offset + limit], 3, limit, offset)

    dropdown, answer, _ = _run(open_page(lambda: None, ThreeRestaurants), "load", [])[-1]
    assert dropdown["choices"] == [[item.name, str(item.id)] for item in everyone]
    assert dropdown["value"] == str(RESTAURANT.id)
    assert "A resposta aparece aqui." in answer


def test_no_restaurants(open_page: Callable[..., TestClient]) -> None:
    class NoRestaurants:
        async def execute(self, *, limit: int, offset: int) -> RestaurantPage:
            return RestaurantPage([], 0, limit, offset)

    received = str(_run(open_page(lambda: None, NoRestaurants), "load", []))
    assert "Nenhum restaurante cadastrado." in received


def test_unavailable_database(open_page: Callable[..., TestClient]) -> None:
    def broken() -> ListRestaurantsUseCase:
        raise OSError("segredo")

    received = str(_run(open_page(lambda: None, broken), "load", []))
    assert RESTAURANTS_UNAVAILABLE_MESSAGE in received
    assert "segredo" not in received


def test_the_report_needs_no_key_and_says_what_was_asked(
    open_page: Callable[..., TestClient],
) -> None:
    reports = Reports()
    client = open_page(lambda: None, reports=reports)
    ((first,),) = _run(client, "report", [str(RESTAURANT.id), None])
    assert (first["restaurant"], first["month"]) == (str(RESTAURANT.id), None)
    assert first["months"] == {
        "choices": [
            ["setembro de 2026 (1 avaliação)", "2026-09"],
            ["agosto de 2026 (31 avaliações)", "2026-08"],
        ],
        "value": "2026-08",  # the choice of the use case, not the first of the list
    }
    assert "O que resolver primeiro em agosto de 2026" in first["html"]
    ((second,),) = _run(client, "report", [str(RESTAURANT.id), "2026-09"])
    assert (second["month"], second["months"]["value"]) == ("2026-09", "2026-09")
    assert reports.asked == [
        (RESTAURANT.id, None, MAX_EVIDENCE_LIMIT),
        (RESTAURANT.id, Month(2026, 9), MAX_EVIDENCE_LIMIT),
    ]


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (["segredo", None], REPORT_UNAVAILABLE_MESSAGE),
        ([["x"], {"segredo": 1}], REPORT_UNAVAILABLE_MESSAGE),
        ([str(RESTAURANT.id), "2026-13"], INVALID_MONTH_MESSAGE),
        ([str(RESTAURANT.id), "<b>segredo</b>"], INVALID_MONTH_MESSAGE),
        ([str(RESTAURANT.id), ["segredo"]], REPORT_UNAVAILABLE_MESSAGE),
    ],
)
def test_a_tampered_report_request_gets_a_simple_message(
    open_page: Callable[..., TestClient],
    caplog: pytest.LogCaptureFixture,
    data: list[Any],
    expected: str,
) -> None:
    reports = Reports()
    ((screen,),) = _run(open_page(lambda: None, reports=reports), "report", data)
    assert expected in screen["html"]
    assert "segredo" not in screen["html"]
    assert "segredo" not in caplog.text
    assert reports.asked == []


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (RestaurantNotFoundError(RESTAURANT.id), "Este restaurante não existe mais"),
        (OSError("segredo"), REPORT_UNAVAILABLE_MESSAGE),
    ],
)
def test_the_report_of_a_deleted_restaurant_or_without_database(
    open_page: Callable[..., TestClient],
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    expected: str,
) -> None:
    client = open_page(lambda: None, reports=Reports(error))
    ((screen,),) = _run(client, "report", [str(RESTAURANT.id), "2026-08"])
    assert expected in screen["html"]
    assert screen["months"] is None
    assert "segredo" not in str(screen) + caplog.text


def test_no_report_without_a_restaurant(open_page: Callable[..., TestClient]) -> None:
    assert _run(open_page(lambda: None), "report", [None, None]) == [[None]]


def test_the_restaurant_is_locked_while_a_question_is_answered(
    open_page: Callable[..., TestClient],
) -> None:
    first, *_, last = _run(open_page(lambda: None), "ask", ASK)
    assert first[3]["interactive"] is False
    assert last[3]["interactive"] is True


def test_routes_the_page_does_not_use_are_closed(open_page: Callable[..., TestClient]) -> None:
    client = open_page(lambda: None)
    for method, path in CLOSED:
        response = client.request(method, f"/app{path}")
        assert (method, path, response.status_code) == (method, path, 404)
        assert response.text == "Not Found"


def test_privacy_options(open_page: Callable[..., TestClient]) -> None:
    html = open_page(lambda: None).get("/app/").text
    config, _ = json.JSONDecoder().raw_decode(html.split("window.gradio_config = ")[1])
    assert config["analytics_enabled"] is False
    assert config["footer_links"] == []
    assert "são enviadas ao Google" in html
    assert "sem enviar nada ao Google" in html
    assert "fonts.googleapis.com" not in html


def test_links_inside_the_page_do_not_load_it_again(open_page: Callable[..., TestClient]) -> None:
    html = open_page(lambda: None).get("/app/").text
    config, _ = json.JSONDecoder().raw_decode(html.split("window.gradio_config = ")[1])
    # With this <base>, they would, if the address had a query: the choices would be lost.
    assert '<base href="./" />' in html
    assert """closest?.('.mq a[href^="#"]')""" in config["head"]
    assert 'location.pathname + location.search + link.getAttribute("href")' in config["head"]


def test_the_interface_is_off_by_default(settings: Settings) -> None:
    assert settings.ui_enabled is False
    with TestClient(create_app(settings)) as client:
        assert client.get("/app/").status_code == 404
        assert client.get("/api/v1/health").status_code == 200


def test_the_interface_can_be_enabled(settings: Settings) -> None:
    pytest.importorskip("gradio")
    app = create_app(settings.model_copy(update={"ui_enabled": True}))
    with TestClient(app) as client:
        assert "MesaIQ" in client.get("/app/").text
        assert client.get("/api/v1/health").status_code == 200
        # The real assembly: no key in the settings of the tests, so no answers.
        assert build_answer_question_use_case(app) is None


def test_the_real_assembly_without_a_database(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    pytest.importorskip("gradio")
    offline = SecretStr("postgresql+asyncpg://user:segredo@127.0.0.1:1/x")
    app = create_app(settings.model_copy(update={"ui_enabled": True, "database_url": offline}))
    with TestClient(app) as client:
        caplog.clear()
        ((screen,),) = _run(client, "report", [str(RESTAURANT.id), None])
    assert REPORT_UNAVAILABLE_MESSAGE in screen["html"]
    assert "segredo" not in str(screen) + caplog.text


def test_without_gradio_only_the_api_is_served(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    for name in [name for name in sys.modules if name.split(".")[0] == "gradio"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.delitem(sys.modules, "mesaiq.presentation.app", raising=False)

    class NoGradio:
        def find_spec(self, name: str, *_: Any) -> None:
            if name == "gradio":
                raise ModuleNotFoundError("No module named 'gradio'", name="gradio")

    monkeypatch.setattr(sys, "meta_path", [NoGradio(), *sys.meta_path])
    app = create_app(settings.model_copy(update={"ui_enabled": True}))
    with TestClient(app) as client:
        assert client.get("/app/").status_code == 404
        assert client.get("/api/v1/health").status_code == 200
    assert "uv sync --extra ui" in caplog.text


@pytest.mark.parametrize("key", ["", "   "])
def test_a_blank_key_is_a_missing_key(
    settings: Settings, caplog: pytest.LogCaptureFixture, key: str
) -> None:
    pytest.importorskip("gradio")
    blank = Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        database_url=settings.database_url,
        gemini_api_key=SecretStr(key),
        ui_enabled=True,
    )
    with TestClient(create_app(blank)) as client:
        assert NO_KEY_MESSAGE in str(_run(client, "ask", ASK))
        for path, body in (("answers", {"question": QUESTION}), ("analyses/process", None)):
            response = client.post(f"/api/v1/restaurants/{RESTAURANT.id}/{path}", json=body)
            assert response.status_code == 503
            assert response.json() == {"detail": "LLM provider is not configured."}
    assert "could not answer" not in caplog.text
