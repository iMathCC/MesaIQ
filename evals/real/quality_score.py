"""Compute the search quality from the answers and write the report.

    uv run python -m evals.real.quality_score
    uv run python -m evals.real.quality_score --stored   (only writes the report again)

Refuses to run while any answer is missing or if a text has changed. Prints only counts.
"""

import argparse
import os
from collections.abc import Sequence
from dataclasses import dataclass
from math import comb
from pathlib import Path

from evals.real.quality_files import (
    FOLDER,
    ORIGIN,
    QUEUE,
    RESULTS_PATH,
    Answer,
    Given,
    Origin,
    QuestionResult,
    Queue,
    Results,
    check_unchanged,
    open_folder,
    read_answers,
    read_private,
    read_questions,
    run_quietly,
    write_private,
)
from evals.real.source import SourceError
from evals.report import table
from evals.search.records import METHODS, TOP, Method
from evals.support.score import wilson

REPORT_PATH = Path(__file__).with_name("QUALITY_REPORT.md")
CRITERION = 24
SIGNIFICANCE = 0.05
NAMES: dict[Method, str] = {"semantic": "MesaIQ", "text": "Por palavras"}
SEEN = {"s": "útil", "n": "não", "?": "dúvida"}


# --- Numbers --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Score:
    questions: int
    hits: int
    mrr: float
    precision: float


def first_useful(answers: Sequence[Answer], useful: str) -> int | None:
    """``useful`` has the answers that count as useful: "s", or "s?" to include the doubts."""
    return next((rank for rank, a in enumerate(answers[:TOP], start=1) if a in useful), None)


def score(rankings: Sequence[Sequence[Answer]], useful: str) -> Score:
    """A position without a result counts as not useful."""
    ranks = [first_useful(ranking, useful) for ranking in rankings]
    total = len(rankings)
    return Score(
        questions=total,
        hits=sum(rank is not None for rank in ranks),
        mrr=sum(1 / rank for rank in ranks if rank) / total,
        precision=sum(a in useful for ranking in rankings for a in ranking[:TOP]) / (TOP * total),
    )


def mcnemar(only_first: int, only_second: int) -> float:
    """Exact two-sided p: how likely is a split at least this uneven, if both were equal."""
    total = only_first + only_second
    tail = sum(comb(total, k) for k in range(min(only_first, only_second) + 1))
    return min(2 * tail / 2**total, 1.0)


def collect(queue: Queue, origin: Origin, given: dict[int, Given]) -> Results:
    """Join the answers to where each item came from. No text goes to the results."""
    check_unchanged(queue, origin)
    if missing := sum(item.id not in given for item in queue.items):
        raise SourceError(f"faltam {missing} respostas de {len(queue.items)}")
    if {number: answer.shown for number, answer in given.items()} != origin.fingerprints:
        raise SourceError("uma resposta é de um texto que mudou")
    questions = read_questions()
    if any(
        queue.items[found.item - 1].question != questions[found.question].text
        for found in origin.found
    ):
        raise SourceError("as perguntas mudaram depois das buscas")

    answers: list[dict[Method, list[Answer]]] = [{m: [] for m in METHODS} for _ in questions]
    for found in sorted(origin.found, key=lambda found: found.rank):
        answers[found.question][found.method].append(given[found.item].answer)
    pairs = [(given[first].answer, given[again].answer) for again, first in origin.repeats.items()]
    return Results(
        date=origin.date,
        commit=origin.commit,
        reviews=origin.reviews,
        items=len(queue.items) - len(origin.repeats),
        repeated=len(pairs),
        repeated_equal=sum(first == again for first, again in pairs),
        repeated_equal_for_criterion=sum((a == "s") == (b == "s") for a, b in pairs),
        questions=[
            QuestionResult(restaurant=q.restaurant, number=q.number, text=q.text, answers=found)
            for q, found in zip(questions, answers, strict=True)
        ],
    )


# --- Report ---------------------------------------------------------------------------------


def _number(value: float, places: int = 2) -> str:
    return f"{value:.{places}f}".replace(".", ",")


def _percent(value: float) -> str:
    return f"{_number(100 * value, 1)}%"


def _scores(results: Results, useful: str) -> str:
    rows = []
    for method in METHODS:
        found = score([q.answers[method] for q in results.questions], useful)
        rows.append(
            [
                NAMES[method],
                f"{found.hits} de {found.questions} ({_percent(found.hits / found.questions)})",
                wilson(found.hits, found.questions).replace(".", ","),
                _number(found.mrr),
                _percent(found.precision),
            ]
        )
    header = ["Busca", f"Acerto@{TOP}", "Intervalo de 95%", f"MRR@{TOP}", f"Precisão@{TOP}"]
    return table(header, rows)


def _pairs(results: Results, useful: str) -> tuple[int, int, int, int]:
    """Questions that both searches got right, only MesaIQ, only the words, and neither."""
    hits = [
        tuple(first_useful(q.answers[method], useful) is not None for method in METHODS)
        for q in results.questions
    ]
    both, mesaiq, words, neither = (
        hits.count(kind) for kind in ((True, True), (True, False), (False, True), (False, False))
    )
    return both, mesaiq, words, neither


def _conclusion(mesaiq: int, words: int) -> str:
    p = mcnemar(mesaiq, words)
    shown = "p < 0,001" if p < 0.001 else f"p = {_number(p, 3)}"
    test = f"teste exato de McNemar, {shown}"
    if p >= SIGNIFICANCE:
        return (
            f"**A diferença não permite dizer que uma busca acerta mais do que a outra** ({test})."
        )
    better = "do MesaIQ" if mesaiq > words else "por palavras"
    return f"Nestas perguntas, a busca {better} acertou mais do que o acaso explicaria ({test})."


def _positions(answers: Sequence[Answer]) -> str:
    return " · ".join(SEEN[answer] for answer in answers) or "nenhum resultado"


def render(results: Results, *, fictional: bool = False) -> str:
    hits = score([q.answers["semantic"] for q in results.questions], "s").hits
    verdict = "cumprido" if hits >= CRITERION else "não cumprido"
    both, mesaiq, words, neither = _pairs(results, "s")
    details = [
        [f"{q.restaurant:02}.{q.number}", q.text, *(_positions(q.answers[m]) for m in METHODS)]
        for q in results.questions
    ]
    title = "# Resultado: qualidade da busca com avaliações reais"
    if fictional:
        title = "# ENSAIO com avaliações fictícias: não é um resultado"
    return (
        "\n\n".join(
            [
                title,
                "O método e o critério foram escritos antes, no "
                "[README](README.md#plano-qualidade-da-busca), assim como as "
                "[perguntas](quality_questions.md). Nenhum texto de avaliação é publicado.",
                "## Critério",
                f"A busca do MesaIQ trouxe ao menos uma avaliação útil entre as {TOP} primeiras em "
                f"**{hits} de {len(results.questions)}** perguntas. O critério era {CRITERION}: "
                f"**{verdict}**.",
                "## As duas buscas",
                "Dúvida conta como não útil:",
                _scores(results, "s"),
                "Se a dúvida contasse como útil:",
                _scores(results, "s?"),
                "## Pergunta a pergunta",
                table(
                    ["As duas acertaram", "Só o MesaIQ", "Só a por palavras", "Nenhuma"],
                    [[str(both), str(mesaiq), str(words), str(neither)]],
                ),
                _conclusion(mesaiq, words),
                "Resposta para cada posição, da primeira à quinta:",
                table(["Pergunta", "Texto", NAMES["semantic"], NAMES["text"]], details),
                "## A mesma pessoa respondeu igual?",
                f"De {results.repeated} itens mostrados de novo, {results.repeated_equal} tiveram "
                f"a mesma resposta. No que importa para o critério, útil ou não, foram "
                f"{results.repeated_equal_for_criterion}. Valeu sempre a primeira resposta.",
                "## Como foi feito",
                f"- **Data das buscas:** {results.date}, no commit `{results.commit}`.\n"
                f"- **Avaliações:** {results.reviews}, de 3 restaurantes.\n"
                f"- **Itens rotulados:** {results.items}, sem contar os repetidos.",
                "## Limites",
                "- São 3 restaurantes e 30 perguntas, e uma só pessoa rotulou.\n"
                "- As perguntas estão em português do Brasil, e quase todas as avaliações são de "
                "Portugal.\n"
                "- Os assuntos são comuns: o resultado não vale para perguntas raras.\n"
                "- Se o assunto não existe naquele restaurante, a pergunta conta como erro.",
            ]
        )
        + "\n"
    )


def run(folder: Path) -> None:
    folder = open_folder(folder)
    queue, origin = read_private(folder / QUEUE, Queue), read_private(folder / ORIGIN, Origin)
    results = collect(queue, origin, read_answers(folder))
    if origin.fictional:  # a rehearsal never reaches the repository
        write_private(folder / RESULTS_PATH.name, results)
        (folder / REPORT_PATH.name).write_text(render(results, fictional=True), encoding="utf-8")
        print(f"Ensaio: {results.items} itens. O relatório ficou na pasta do ensaio.")
        return
    RESULTS_PATH.write_text(results.model_dump_json(indent=1) + "\n", encoding="utf-8")
    REPORT_PATH.write_text(render(results), encoding="utf-8")
    print(f"{results.items} itens. Escritos: {RESULTS_PATH.name} e {REPORT_PATH.name}.")


def rewrite() -> None:
    results = Results.model_validate_json(RESULTS_PATH.read_bytes())
    REPORT_PATH.write_text(render(results), encoding="utf-8")
    print("Relatório escrito.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Calcula a qualidade das buscas.")
    parser.add_argument("--folder", type=Path, default=FOLDER)
    parser.add_argument("--stored", action="store_true", help="só refaz o texto do relatório")
    args = parser.parse_args()
    os.umask(0o022)
    return run_quietly(rewrite if args.stored else lambda: run(args.folder))


if __name__ == "__main__":
    raise SystemExit(main())
