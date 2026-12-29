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
    NO_ANSWER_YET_MESSAGE,
    NO_KEY_MESSAGE,
    NO_RESTAURANT_CHOSEN_MESSAGE,
    NO_RESTAURANTS_MESSAGE,
    NO_SOURCES_MESSAGE,
    NO_SOURCES_YET_MESSAGE,
    RESTAURANTS_UNAVAILABLE_MESSAGE,
    error_message,
    format_answer,
    format_error,
    format_hint,
    format_loading,
    format_sources,
)
from mesaiq.presentation.route_filter import OnlyUsedRoutes

logger = logging.getLogger(__name__)

UI_PATH = "/app"
ASK_LABEL = "Perguntar"
TAGLINE = "Pergunte sobre as avaliações de um restaurante. Cada resposta mostra as fontes."
NOTICE = (
    "Demonstração com dados fictícios. "
    "A pergunta e as avaliações encontradas são enviadas ao Google."
)
EXAMPLES = (
    "Qual foi a nota média em agosto de 2026?",
    "O que os clientes dizem sobre o atendimento dos garçons?",
    "O restaurante aceita vale-refeição?",
)

# Text and links have at least 4.5:1 of contrast in the light and in the dark theme.
CSS = """
.gradio-container { --mq-link: #1d4ed8; --mq-muted: #52525b; }
.dark .gradio-container, .gradio-container.dark { --mq-link: #93c5fd; --mq-muted: #b4b4bd; }
.gradio-container > .main { max-width: 1100px !important; padding: 16px !important; }
.mq .html-container { padding: 0; }
.gradio-container :focus-visible { outline: 2px solid var(--mq-link) !important;
  outline-offset: 2px; }
.mq h1 { font-size: 1.5rem; font-weight: 700; }
.mq h2 { font-size: 1.125rem; font-weight: 600; }
.mq h3 { font-weight: 600; margin: 0 0 6px; }
.mq a { color: var(--mq-link); text-decoration: underline; }
.mq-box { border: 1px solid var(--border-color-primary); border-radius: 8px;
  background: var(--block-background-fill); padding: 8px 12px; margin-bottom: 8px; }
.mq-box:target { border-color: var(--mq-link); }
.mq-error { border-left: 4px solid #dc2626; }
.mq-warning { border-left: 4px solid #d97706; }
.mq-no-data { border: 2px dashed var(--color-accent); font-weight: 600; }
.mq-claims { list-style: decimal; padding-left: 24px; }
.mq-claims li { margin-bottom: 12px; }
.mq-details, .mq-notice, .mq-hint { color: var(--mq-muted); }
.mq-details, .mq-notice { font-size: 0.8125rem; }
.mq-value { font-size: 1.125rem; }
.mq-review { white-space: pre-wrap; margin: 4px 0; padding-left: 8px;
  border-left: 3px solid var(--border-color-primary); }
.mq-claims, .mq-box { overflow-wrap: anywhere; }
.mq-ask { align-items: end; }
/* Gradio opens the list again when the keyboard leaves the field with Tab. */
.mq-restaurant:not(:focus-within) [role="listbox"] { display: none !important; }
.mq-examples { align-items: center; gap: 8px; }
.mq-examples > * { flex: 0 1 auto !important; width: auto !important; min-width: 0 !important; }
.mq-examples button { padding: 4px 10px; }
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
    no_sources = format_hint(NO_SOURCES_MESSAGE)
    if not restaurant_id:
        return format_error(NO_RESTAURANT_CHOSEN_MESSAGE), no_sources
    try:
        use_case = get_use_case()
        if use_case is None:
            return format_error(NO_KEY_MESSAGE), no_sources
        result = await use_case.execute(restaurant_id=UUID(restaurant_id), question=question)
        answer = AnswerResponse.from_dto(result)
        return format_answer(answer), format_sources(answer)
    except Exception as exc:
        # The message of an unknown error may quote the question or the database.
        logger.warning("The interface could not answer: %s", type(exc).__name__)
        return format_error(error_message(exc)), no_sources


def _html(content: str) -> gr.HTML:
    """Inert HTML with the styles of ``CSS`` only."""
    return gr.HTML(content, elem_classes="mq", js_on_load=None, apply_default_css=False)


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
        if not choices:
            return gr.update(choices=[]), format_error(NO_RESTAURANTS_MESSAGE)
        first_id = choices[0][1]
        return gr.update(choices=choices, value=first_id), format_hint(NO_ANSWER_YET_MESSAGE)

    async def ask(restaurant_id: str | None, question: str) -> AsyncIterator[Screen]:
        yield format_loading(), "", gr.update(value="Respondendo…", interactive=False)
        answer, sources = await answer_screen(get_answer_question, restaurant_id, question)
        yield answer, sources, gr.update(value=ASK_LABEL, interactive=True)

    page = gr.Blocks(title="MesaIQ", analytics_enabled=False)
    with page:
        _html(f'<h1>MesaIQ</h1><p>{TAGLINE}</p><p class="mq-notice">{NOTICE}</p>')
        with gr.Row(elem_classes="mq-ask"):
            restaurant = gr.Dropdown(
                choices=[],
                value=None,
                label="Restaurante",
                filterable=False,
                elem_classes="mq-restaurant",
                scale=1,
                min_width=220,
            )
            question = gr.Textbox(
                label="Pergunta",
                lines=1,
                max_lines=4,
                max_length=MAX_QUESTION_LENGTH,
                scale=3,
                min_width=300,
            )
            button = gr.Button(ASK_LABEL, variant="primary", scale=0, min_width=140)
        with gr.Row(elem_classes="mq-examples"):
            _html("Exemplos:")
            for example in EXAMPLES:
                # Runs in the browser only, and does not send the question.
                gr.Button(example, size="sm").click(
                    fn=None, js=f"() => {json.dumps(example)}", outputs=question
                )
        with gr.Row():
            with gr.Column(scale=1, min_width=300):
                _html("<h2>Resposta</h2>")
                answer = _html(format_hint(NO_ANSWER_YET_MESSAGE))
            with gr.Column(scale=1, min_width=300):
                _html("<h2>Fontes</h2>")
                sources = _html(format_hint(NO_SOURCES_YET_MESSAGE))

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
            font=["system-ui", "sans-serif"],
            font_mono=["ui-monospace", "monospace"],
            spacing_size="sm",
        ).set(  # a darker orange, so that the white text of the button can be read
            button_primary_background_fill="*primary_700",
            button_primary_background_fill_dark="*primary_700",
            button_primary_background_fill_hover="*primary_800",
            button_primary_background_fill_hover_dark="*primary_800",
        ),
        css=CSS,
        head=HEAD,
    )
