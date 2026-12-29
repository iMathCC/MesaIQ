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
from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.services.question import MAX_QUESTION_LENGTH
from mesaiq.application.use_cases.answer_question import AnswerQuestionUseCase
from mesaiq.application.use_cases.get_priorities import (
    MAX_EVIDENCE_LIMIT,
    GetPrioritiesUseCase,
    ListReportMonthsUseCase,
)
from mesaiq.application.use_cases.list_restaurants import ListRestaurantsUseCase
from mesaiq.application.use_cases.list_reviews import MAX_PAGE_SIZE
from mesaiq.domain.month import Month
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
from mesaiq.presentation.report import format_report, month_label, report_error_message
from mesaiq.presentation.route_filter import OnlyUsedRoutes

logger = logging.getLogger(__name__)

UI_PATH = "/app"
ASK_LABEL = "Perguntar"
TAGLINE = "Veja o que os clientes mais criticam e pergunte sobre as avaliações de um restaurante."
NOTICE = "Demonstração com dados fictícios."
REPORT_NOTICE = "Este relatório é calculado neste computador, sem enviar nada ao Google."
ASK_NOTICE = "A pergunta e as avaliações encontradas são enviadas ao Google."
EXAMPLES = (
    "Qual foi a nota média em agosto de 2026?",
    "O que os clientes dizem sobre o atendimento dos garçons?",
    "O restaurante aceita vale-refeição?",
)

# Text and links have at least 4.5:1 of contrast in the light and in the dark theme.
CSS = """
.gradio-container { --mq-link: #1d4ed8; --mq-muted: #52525b; --mq-tab: #c2410c; }
.dark .gradio-container, .gradio-container.dark { --mq-link: #93c5fd; --mq-muted: #b4b4bd;
  --mq-tab: #fdba74; }
.gradio-container > .main { max-width: 1100px !important; padding: 16px !important; }
.mq .html-container { padding: 0; }
.gradio-container :focus-visible { outline: 2px solid var(--mq-link) !important;
  outline-offset: 2px; }
.mq h1 { font-size: 1.5rem; font-weight: 700; }
.mq h2 { font-size: 1.125rem; font-weight: 600; }
.mq h3, .mq h4 { font-weight: 600; margin: 0 0 6px; }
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
.mq-claims, .mq-box, .mq-list { overflow-wrap: anywhere; }
.mq-report h3 { font-size: 1.0625rem; margin-top: 16px; }
.mq-report h4 { font-size: 1rem; }
.mq-opening { font-size: 1.125rem; font-weight: 600; margin: 8px 0; }
button[role="tab"][aria-selected="true"] { color: var(--mq-tab) !important; }
.mq-report h3 + p { margin-bottom: 6px; }
.mq-list { list-style: disc; padding-left: 20px; }
.mq-evidence { margin-top: 8px; }
.mq summary { cursor: pointer; color: var(--mq-link); padding: 6px 0; }
.mq-ask { align-items: end; }
/* Gradio opens the list again when the keyboard leaves the field with Tab. */
.mq-select:not(:focus-within) [role="listbox"] { display: none !important; }
.mq-examples { align-items: center; gap: 8px; }
.mq-examples > * { flex: 0 1 auto !important; width: auto !important; min-width: 0 !important; }
.mq-examples button { padding: 4px 10px; }
"""
# Gradio sets <base href="./">. With anything after "?" in the address, a link to a part of the
# page would load it again, and the restaurant and the month chosen would be lost.
HEAD = """<script>
document.documentElement.lang = "pt-BR";
document.addEventListener("click", (event) => {
    const link = event.target.closest?.('.mq a[href^="#"]');
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    location.href = location.pathname + location.search + link.getAttribute("href");
});
</script>"""

type Screen = tuple[str, str, Any, Any]  # answer, sources, the button and the restaurant

LOADING_REPORT = '<div class="mq-box" role="status">Montando o relatório…</div>'

# These run in the browser only. Every change of restaurant or month asks for a report, and
# the reports may arrive in any order: each one says what it is about, and is shown only if
# that is still what the reader has chosen. Gradio also reports a change when the keyboard
# just leaves the field: ``shown`` tells what is on the screen, and then nothing is redrawn.
_SAME = '{__type__: "update"}'
_CLEAR_RESTAURANT = f"""(shown, restaurant) => {{
    const same = {_SAME};
    if (shown && shown.restaurant === restaurant) return [same, same, same, same, same];
    return [
        null,
        {{__type__: "update", choices: [], value: null}},
        {json.dumps(LOADING_REPORT)},
        {json.dumps(format_hint(NO_ANSWER_YET_MESSAGE))},
        {json.dumps(format_hint(NO_SOURCES_YET_MESSAGE))}
    ];
}}"""
_CLEAR_MONTH = f"""(shown, month) => {{
    const same = {_SAME};
    if (shown && shown.month === month) return [same, same];
    return [null, {json.dumps(LOADING_REPORT)}];
}}"""
_SHOW_REPORT = f"""(loaded, shown, restaurant, month) => {{
    const same = {_SAME};
    const isAsked = loaded && loaded.restaurant === restaurant && loaded.month === (month || null);
    const isShown = shown && shown.restaurant === restaurant && shown.month === (month || null);
    if (!isAsked || isShown) return [same, same, same];
    if (!loaded.months) return [null, same, loaded.html];
    return [
        {{restaurant, month: loaded.months.value}},
        {{__type__: "update", ...loaded.months}},
        loaded.html
    ];
}}"""
_LOCK = '() => ({__type__: "update", interactive: false})'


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


async def report_screen(
    get_priorities: Callable[[], GetPrioritiesUseCase],
    get_months: Callable[[], ListReportMonthsUseCase],
    config: AnalysisConfig,
    restaurant_id: Any,
    month: Any,
) -> dict[str, Any] | None:
    """Return the report or a message, with what was asked for. None without a restaurant.

    ``months`` has the list of months and the one shown, chosen by the use case at first.
    """
    if not restaurant_id:
        return None
    screen = {"restaurant": restaurant_id, "month": month or None, "months": None}
    try:
        restaurant = UUID(restaurant_id)
        report = await get_priorities().execute(
            restaurant_id=restaurant,
            month=Month.parse(month) if month else None,
            evidence_limit=MAX_EVIDENCE_LIMIT,
        )
        months = await get_months().execute(restaurant_id=restaurant)
        screen["months"] = {
            "choices": [(month_label(count), str(count.month)) for count in months],
            "value": str(report.month.month) if report.month else None,
        }
        return screen | {"html": format_report(report, config)}
    except Exception as exc:
        # The message of an unknown error may quote the request or the database.
        logger.warning("The interface could not show the report: %s", type(exc).__name__)
        return screen | {"html": format_error(report_error_message(exc))}


def _html(content: str, *classes: str) -> gr.HTML:
    """Inert HTML with the styles of ``CSS`` only."""
    return gr.HTML(content, elem_classes=["mq", *classes], js_on_load=None, apply_default_css=False)


def _dropdown(label: str) -> gr.Dropdown:
    return gr.Dropdown(
        choices=[], value=None, label=label, filterable=False, elem_classes="mq-select"
    )


def build_page(
    get_list_restaurants: Callable[[], ListRestaurantsUseCase],
    get_answer_question: Callable[[], AnswerQuestionUseCase | None],
    get_priorities: Callable[[], GetPrioritiesUseCase],
    get_months: Callable[[], ListReportMonthsUseCase],
    config: AnalysisConfig,
) -> gr.Blocks:
    """Assemble the components and their events."""

    async def load() -> tuple[Any, str, str]:
        try:
            choices = await list_choices(get_list_restaurants())
        except Exception as exc:
            logger.warning("The interface could not list restaurants: %s", type(exc).__name__)
            message = format_error(RESTAURANTS_UNAVAILABLE_MESSAGE)
            return gr.update(choices=[]), message, message
        if not choices:
            message = format_error(NO_RESTAURANTS_MESSAGE)
            return gr.update(choices=[]), message, message
        first_id = choices[0][1]
        hint = format_hint(NO_ANSWER_YET_MESSAGE)
        return gr.update(choices=choices, value=first_id), hint, LOADING_REPORT

    async def show(restaurant_id: Any, month: Any) -> dict[str, Any] | None:
        return await report_screen(get_priorities, get_months, config, restaurant_id, month)

    async def ask(restaurant_id: str | None, question: str) -> AsyncIterator[Screen]:
        locked = gr.update(interactive=False)
        yield format_loading(), "", gr.update(value="Respondendo…", interactive=False), locked
        answer, sources = await answer_screen(get_answer_question, restaurant_id, question)
        button = gr.update(value=ASK_LABEL, interactive=True)
        yield answer, sources, button, gr.update(interactive=True)

    page = gr.Blocks(title="MesaIQ", analytics_enabled=False)
    with page:
        _html(f'<h1>MesaIQ</h1><p>{TAGLINE}</p><p class="mq-notice">{NOTICE}</p>')
        restaurant = _dropdown("Restaurante")
        with gr.Tab("O que resolver primeiro"):
            _html(f'<p class="mq-notice">{REPORT_NOTICE}</p>')
            month = _dropdown("Mês")
            report = _html(LOADING_REPORT, "mq-report")
            loaded = gr.JSON(visible=False)  # what the server sent, before being checked
            shown = gr.JSON(visible=False)  # the restaurant and month on the screen
        with gr.Tab(ASK_LABEL):
            _html(f'<p class="mq-notice">{ASK_NOTICE}</p>')
            with gr.Row(elem_classes="mq-ask"):
                question = gr.Textbox(
                    label="Pergunta",
                    lines=1,
                    max_lines=4,
                    max_length=MAX_QUESTION_LENGTH,
                    scale=3,
                    min_width=280,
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
                with gr.Column(scale=1, min_width=280):
                    _html("<h2>Resposta</h2>")
                    answer = _html(format_hint(NO_ANSWER_YET_MESSAGE))
                with gr.Column(scale=1, min_width=280):
                    _html("<h2>Fontes</h2>")
                    sources = _html(format_hint(NO_SOURCES_YET_MESSAGE))

        opened = page.load(
            load,
            outputs=[restaurant, answer, report],
            show_progress="hidden",
            api_visibility="private",
        )
        other_restaurant = restaurant.input(
            fn=None,
            js=_CLEAR_RESTAURANT,
            inputs=[shown, restaurant],
            outputs=[shown, month, report, answer, sources],
            trigger_mode="multiple",
        )
        other_month = month.input(
            fn=None,
            js=_CLEAR_MONTH,
            inputs=[shown, month],
            outputs=[shown, report],
            trigger_mode="multiple",
        )
        for changed in (opened, other_restaurant, other_month):
            changed.then(
                show,
                inputs=[restaurant, month],
                outputs=loaded,
                preprocess=False,  # for the same reason as below
                show_progress="hidden",
                trigger_mode="multiple",
                concurrency_limit=None,
                api_visibility="private",
            ).then(
                fn=None,
                js=_SHOW_REPORT,
                inputs=[loaded, shown, restaurant, month],
                outputs=[shown, month, report],
                trigger_mode="multiple",
            )
        asked = [button.click, question.submit]
        # At once, so that no answer can arrive after the reader has changed the restaurant.
        gr.on(asked, fn=None, js=_LOCK, outputs=restaurant)
        gr.on(
            asked,
            ask,
            inputs=[restaurant, question],
            outputs=[answer, sources, button, restaurant],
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
    get_priorities: Callable[[], GetPrioritiesUseCase],
    get_months: Callable[[], ListReportMonthsUseCase],
    config: AnalysisConfig,
) -> None:
    """Mount the page at ``/app``.

    What is off is said here, because Gradio also reads some of these from the environment.
    """
    gr.mount_gradio_app(
        app,
        build_page(get_list_restaurants, get_answer_question, get_priorities, get_months, config),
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
