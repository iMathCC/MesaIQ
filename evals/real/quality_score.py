"""Compute the search quality from the answers and write the report.

    uv run python -m evals.real.quality_score
    uv run python -m evals.real.quality_score --stored   (only writes the report again)

Refuses to run while there is something to read, unless the limit was reached, or if a
text has changed. Prints only counts.
"""

import argparse
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import comb
from pathlib import Path

from evals.real.quality_files import (
    FOLDER,
    MAX_NEW_ANSWERS,
    ORIGIN,
    QUEUE,
    RESULTS_PATH,
    Answer,
    Given,
    Origin,
    QuestionResult,
    Queue,
    Results,
    Unread,
    check_unchanged,
    open_folder,
    read_answers,
    read_earlier_answers,
    read_private,
    read_questions,
    run_quietly,
    write_private,
)
from evals.real.quality_reading import Reading, lists_of, new_answers
from evals.real.source import SourceError
from evals.report import table
from evals.search.records import METHODS, TOP, Method
from evals.support.score import wilson

REPORT_PATH = Path(__file__).with_name("QUALITY_REPORT.md")
CRITERION = 24
SIGNIFICANCE = 0.05
NAMES: dict[Method, str] = {"semantic": "MesaIQ", "text": "Por palavras"}
SEEN = {"s": "útil", "n": "não", "?": "dúvida", "-": "não lida"}

type Ranking = Sequence[Answer | Unread]


# --- Numbers --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Score:
    questions: int
    hits: int
    # Only of the lists where the position of the first useful review is certain.
    mrr: float | None
    mrr_lists: int


def is_hit(ranking: Ranking, useful: str) -> bool:
    """``useful`` has the answers that count as useful: "s", or "s?" to include the doubts."""
    return any(answer in useful for answer in ranking)


def reciprocal_rank(ranking: Ranking, useful: str) -> float | None:
    """None when a position not read could have an earlier useful review."""
    for rank, answer in enumerate(ranking, start=1):
        if answer == "-":
            return None
        if answer in useful:
            return 1 / rank
    return 0.0


def is_unfinished(ranking: Ranking) -> bool:
    """The limit came before a useful review or the end of the list."""
    return "s" not in ranking and "-" in ranking


def score(rankings: Sequence[Ranking], useful: str) -> Score:
    known = [r for ranking in rankings if (r := reciprocal_rank(ranking, useful)) is not None]
    return Score(
        questions=len(rankings),
        hits=sum(is_hit(ranking, useful) for ranking in rankings),
        mrr=sum(known) / len(known) if known else None,
        mrr_lists=len(known),
    )


def mcnemar(only_first: int, only_second: int) -> float:
    """Exact two-sided p: how likely is a split at least this uneven, if both were equal."""
    total = only_first + only_second
    tail = sum(comb(total, k) for k in range(min(only_first, only_second) + 1))
    return min(2 * tail / 2**total, 1.0)


def collect(
    queue: Queue, origin: Origin, given: Mapping[int, Given], earlier: Mapping[int, Given]
) -> Results:
    """Join the answers to where each item came from. No text goes to the results."""
    check_unchanged(queue, origin)
    if any(origin.fingerprints.get(item) != answer.shown for item, answer in given.items()):
        raise SourceError("uma resposta é de um texto que mudou")
    questions = read_questions()
    if any(
        queue.items[found.item - 1].question != questions[found.question].text
        for found in origin.found
    ):
        raise SourceError("as perguntas mudaram depois das buscas")
    done = new_answers(given, earlier)
    if Reading(origin.found).next_item(given) is not None and done < MAX_NEW_ANSWERS:
        raise SourceError(
            f"ainda há o que ler, com {done} respostas novas de no máximo {MAX_NEW_ANSWERS}"
        )

    lists = lists_of(origin.found)
    return Results(
        date=origin.date,
        commit=origin.commit,
        reviews=origin.reviews,
        items=len(queue.items) - len(origin.repeats),
        earlier_answers=len(earlier),
        new_answers=done,
        questions=[
            QuestionResult(
                restaurant=question.restaurant,
                number=question.number,
                text=question.text,
                answers={
                    method: [
                        given[item].answer if item in given else "-"
                        for item in lists.get((position, method), ())
                    ]
                    for method in METHODS
                },
            )
            for position, question in enumerate(questions)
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
                "—" if found.mrr is None else _number(found.mrr),
                f"{found.mrr_lists} de {found.questions}",
            ]
        )
    header = ["Busca", f"Acerto@{TOP}", "Intervalo de 95%", f"MRR@{TOP}", "Listas do MRR"]
    return table(header, rows)


def _pairs(results: Results, useful: str) -> tuple[int, int, int, int]:
    """Questions that both searches got right, only MesaIQ, only the words, and neither."""
    hits = [
        tuple(is_hit(q.answers[method], useful) for method in METHODS) for q in results.questions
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


def _positions(answers: Ranking) -> str:
    return " · ".join(SEEN[answer] for answer in answers) or "nenhum resultado"


def render(results: Results, *, fictional: bool = False) -> str:
    hits = score([q.answers["semantic"] for q in results.questions], "s").hits
    verdict = "cumprido" if hits >= CRITERION else "não cumprido"
    both, mesaiq, words, neither = _pairs(results, "s")
    unfinished = {m: sum(is_unfinished(q.answers[m]) for q in results.questions) for m in METHODS}
    if any(unfinished.values()):
        limit = (
            f"**O limite de {MAX_NEW_ANSWERS} respostas novas chegou antes do fim.** Ficaram "
            f"sem útil encontrada e sem leitura completa "
            f"{unfinished['semantic']} listas do MesaIQ e "
            f"{unfinished['text']} da busca por palavras. Elas contam como erro, então os "
            "acertos podem ser maiores do que os mostrados."
        )
    else:
        limit = (
            f"O limite de {MAX_NEW_ANSWERS} respostas novas não interrompeu nenhuma lista, então o "
            f"acerto@{TOP} é o mesmo que a leitura de todos os itens daria."
        )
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
                limit,
                "## As duas buscas",
                "Dúvida conta como não útil:",
                _scores(results, "s"),
                "Se a dúvida contasse como útil:",
                _scores(results, "s?"),
                f"O MRR@{TOP} usa só as listas em que a posição da primeira útil é conhecida com "
                "certeza. As que ficam de fora não são um sorteio, então ele **não serve para "
                "comparar as duas buscas**.",
                "## Pergunta a pergunta",
                table(
                    ["As duas acertaram", "Só o MesaIQ", "Só a por palavras", "Nenhuma"],
                    [[str(both), str(mesaiq), str(words), str(neither)]],
                ),
                _conclusion(mesaiq, words),
                "Resposta para cada posição, da primeira à quinta:",
                table(["Pergunta", "Texto", NAMES["semantic"], NAMES["text"]], details),
                "## Leitura até a primeira útil",
                f"Cada busca de cada pergunta é uma lista de até {TOP} resultados, lida da "
                "primeira posição em diante e só até a primeira avaliação útil. Um item que está "
                "nas duas buscas foi lido uma vez e vale para as duas. Por isso há posições não "
                "lidas na tabela acima.",
                "**Esta não era a regra original.** O plano era ler todos os itens, e isso era "
                "trabalho demais para uma pessoa. A regra "
                "[mudou](README.md#mudança-nas-regras-leitura-até-a-primeira-útil) quando "
                f"{results.earlier_answers} itens já tinham resposta e nenhum resultado tinha "
                "sido calculado nem visto. As perguntas, as buscas e o critério não mudaram. "
                f"Deixaram de ser medidos a precisão@{TOP} e se a pessoa responde igual a itens "
                "repetidos.",
                "## Como foi feito",
                f"- **Data das buscas:** {results.date}, no commit `{results.commit}`.\n"
                f"- **Avaliações:** {results.reviews}, de 3 restaurantes.\n"
                f"- **Itens trazidos pelas buscas:** {results.items}.\n"
                f"- **Respostas:** {results.earlier_answers} de antes da mudança e "
                f"{results.new_answers} novas.",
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
    given = read_answers(folder)
    results = collect(queue, origin, given, read_earlier_answers(folder, given))
    if origin.fictional:  # a rehearsal never reaches the repository
        write_private(folder / RESULTS_PATH.name, results)
        (folder / REPORT_PATH.name).write_text(render(results, fictional=True), encoding="utf-8")
        print(
            f"Ensaio: {results.new_answers} respostas novas. O relatório ficou na pasta do ensaio."
        )
        return
    RESULTS_PATH.write_text(results.model_dump_json(indent=1) + "\n", encoding="utf-8")
    REPORT_PATH.write_text(render(results), encoding="utf-8")
    print(
        f"{results.new_answers} respostas novas. "
        f"Escritos: {RESULTS_PATH.name} e {REPORT_PATH.name}."
    )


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
