"""The page, in Gradio Blocks, and how it is mounted on FastAPI at ``/app``.

It only calls use cases and shows their result. Nothing here reads the database, calls a
model, or stores or logs a question.
"""

import json
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any
from uuid import UUID

import gradio as gr
from fastapi import FastAPI
from starlette.middleware import Middleware

from mesaiq.api.routes.answers import AnswerResponse
from mesaiq.application.services.question import MAX_QUESTION_LENGTH
from mesaiq.application.use_cases.answer_question import AnswerQuestionUseCase
from mesaiq.application.use_cases.list_restaurants import ListRestaurantsUseCase
from mesaiq.application.use_cases.list_reviews import MAX_PAGE_SIZE
from mesaiq.presentation.formatting import (
    NO_KEY_MESSAGE,
    NO_RESTAURANT_CHOSEN_MESSAGE,
    NO_RESTAURANTS_MESSAGE,
    RESTAURANTS_UNAVAILABLE_MESSAGE,
    error_message,
    format_answer,
    format_error,
    format_loading,
    format_sources,
)
from mesaiq.presentation.route_filter import OnlyUsedRoutes

logger = logging.getLogger(__name__)

UI_PATH = "/app"
ASK_LABEL = "Perguntar"
NOTICE = (
    "Demonstração com dados fictícios. "
    "A pergunta e as avaliações encontradas são enviadas ao Google."
)
EXAMPLES = (
    "Qual foi a nota média em agosto de 2026?",
    "O que os clientes dizem sobre o atendimento dos garçons?",
    "O restaurante aceita vale-refeição?",
)

# Only variables of the theme, so that the light and the dark modes both work.
CSS = """
.mq-box { border: 1px solid var(--border-color-primary); border-radius: 8px;
  background: var(--block-background-fill); padding: 12px; margin-bottom: 12px; }
.mq-box:target { border-color: var(--color-accent); }
.mq-box p, .mq-claims p { margin: 0 0 4px; }
.mq-error { border-left: 4px solid #dc2626; }
.mq-warning { border-left: 4px solid #d97706; }
.mq-no-data { border: 2px dashed var(--color-accent); font-weight: 600; }
.mq-claims { list-style: decimal; padding-left: 24px; }
.mq-claims li { margin-bottom: 16px; }
.mq-details, .mq-notice { display: block !important; font-size: 0.875rem; opacity: 0.8; }
.mq-details a { margin: 0 !important; }
.mq-value { font-size: 1.5rem; font-weight: 600; }
.mq-review { white-space: pre-wrap; overflow-wrap: anywhere; margin: 8px 0; }
"""
HEAD = '<script>document.documentElement.lang = "pt-BR"</script>'

type Screen = tuple[str, str, Any]  # answer, sources and the button


async def list_choices(use_case: ListRestaurantsUseCase) -> list[tuple[str, str]]:
    """Read the name and id of every restaurant, page by page."""
    choices: list[tuple[str, str]] = []
    while True:
        page = await use_case.execute(limit=MAX_PAGE_SIZE, offset=len(choices))
        choices += [(restaurant.name, str(restaurant.id)) for restaurant in page.items]
        if not page.items or len(choices) >= page.total:
            return choices


async def answer_screen(
    get_use_case: Callable[[], AnswerQuestionUseCase | None],
    restaurant_id: str | None,
    question: str,
) -> tuple[str, str]:
    """Return the answer and its sources, or a message with no source at all."""
    if not restaurant_id:
        return format_error(NO_RESTAURANT_CHOSEN_MESSAGE), ""
    try:
        use_case = get_use_case()
        if use_case is None:
            return format_error(NO_KEY_MESSAGE), ""
        result = await use_case.execute(restaurant_id=UUID(restaurant_id), question=question)
        answer = AnswerResponse.from_dto(result)
        return format_answer(answer), format_sources(answer)
    except Exception as exc:
        # The message of an unknown error may quote the question or the database.
        logger.warning("The interface could not answer: %s", type(exc).__name__)
        return format_error(error_message(exc)), ""


def build_page(
    get_list_restaurants: Callable[[], ListRestaurantsUseCase],
    get_answer_question: Callable[[], AnswerQuestionUseCase | None],
) -> gr.Blocks:
    """Assemble the components and their events."""

    async def load() -> tuple[Any, str]:
        try:
            choices = await list_choices(get_list_restaurants())
        except Exception as exc:
            logger.warning("The interface could not list restaurants: %s", type(exc).__name__)
            return gr.update(choices=[]), format_error(RESTAURANTS_UNAVAILABLE_MESSAGE)
        chosen = choices[0][1] if len(choices) == 1 else None
        message = "" if choices else format_error(NO_RESTAURANTS_MESSAGE)
        return gr.update(choices=choices, value=chosen), message

    async def ask(restaurant_id: str | None, question: str) -> AsyncIterator[Screen]:
        yield format_loading(), "", gr.update(value="Respondendo…", interactive=False)
        answer, sources = await answer_screen(get_answer_question, restaurant_id, question)
        yield answer, sources, gr.update(value=ASK_LABEL, interactive=True)

    page = gr.Blocks(title="MesaIQ", analytics_enabled=False)
    with page:
        gr.HTML("<h1>MesaIQ</h1>", js_on_load=None)
        gr.HTML(f'<p class="mq-notice">{NOTICE}</p>', js_on_load=None)
        restaurant = gr.Dropdown(choices=[], value=None, label="Restaurante", filterable=False)
        question = gr.Textbox(
            label="Pergunta", lines=1, max_lines=4, max_length=MAX_QUESTION_LENGTH
        )
        with gr.Row():
            for example in EXAMPLES:
                # Runs in the browser only, and does not send the question.
                gr.Button(example, size="sm").click(
                    fn=None, js=f"() => {json.dumps(example)}", outputs=question
                )
        button = gr.Button(ASK_LABEL, variant="primary")
        with gr.Row():
            with gr.Column(scale=3, min_width=320):
                gr.HTML("<h2>Resposta</h2>", js_on_load=None)
                answer = gr.HTML(js_on_load=None)
            with gr.Column(scale=2, min_width=320):
                gr.HTML("<h2>Fontes</h2>", js_on_load=None)
                sources = gr.HTML(js_on_load=None)

        page.load(
            load, outputs=[restaurant, answer], show_progress="hidden", api_visibility="private"
        )
        gr.on(
            [button.click, question.submit],
            ask,
            inputs=[restaurant, question],
            outputs=[answer, sources, button],
            # Gradio would refuse, in English and listing the ids, the choice of a page left
            # open while the server restarted. The use case checks the restaurant anyway.
            preprocess=False,
            show_progress="hidden",
            trigger_mode="once",
            concurrency_limit=1,
            api_visibility="private",
        )
    return page


def mount_ui(
    app: FastAPI,
    get_list_restaurants: Callable[[], ListRestaurantsUseCase],
    get_answer_question: Callable[[], AnswerQuestionUseCase | None],
) -> None:
    """Mount the page at ``/app``.

    What is off is said here, because Gradio also reads some of these from the environment.
    """
    gr.mount_gradio_app(
        app,
        build_page(get_list_restaurants, get_answer_question),
        path=UI_PATH,
        app_kwargs={"middleware": [Middleware(OnlyUsedRoutes)]},
        footer_links=[],
        run_history=False,  # it would keep the questions in the browser
        show_error=False,
        ssr_mode=False,
        enable_monitoring=False,
        pwa=False,
        mcp_server=False,
        # Fonts of the system: the default theme downloads them from Google.
        theme=gr.themes.Default(
            font=["system-ui", "sans-serif"], font_mono=["ui-monospace", "monospace"]
        ),
        css=CSS,
        head=HEAD,
    )
