"""Compute the search metrics from the labeled file.

    uv run python -m evals.search.score

Refuses to run while any item has no label. Uses no model and no database.
"""

import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from evals.report import number, ratio, table
from evals.search.records import (
    LABELS_PATH,
    ORIGIN_PATH,
    QUESTIONS_PATH,
    REVIEWS_PATH,
    TOP,
    LabelItem,
    Method,
    Origin,
    Question,
    SearchReview,
)

METHOD_NAMES: dict[Method, str] = {"semantic": "semântica", "text": "por palavras"}


@dataclass(frozen=True)
class SearchScore:
    """Metrics over the first TOP results of each question."""

    questions: int
    hits: int
    mrr: float | None
    # Questions without any relevant item have no recall, and are left out of its mean only.
    recall: float | None
    recall_questions: int


def score(
    rankings: Mapping[str, Sequence[str]], relevant: Mapping[str, Collection[str]]
) -> SearchScore:
    """Score one method.

    ``rankings`` has the results of every question, best first, even when there are none.
    ``relevant`` has all the relevant items labeled for the question, found by any method.
    """
    hits = 0
    reciprocal: list[float] = []
    recalls: list[float] = []
    for question, ranking in rankings.items():
        expected = set(relevant[question])
        ranks = [rank for rank, item in enumerate(ranking[:TOP], start=1) if item in expected]
        hits += bool(ranks)
        reciprocal.append(1 / ranks[0] if ranks else 0.0)
        if expected:
            recalls.append(len(ranks) / len(expected))
    return SearchScore(
        questions=len(rankings),
        hits=hits,
        mrr=sum(reciprocal) / len(reciprocal) if reciprocal else None,
        recall=sum(recalls) / len(recalls) if recalls else None,
        recall_questions=len(recalls),
    )


def build_report(
    questions: Sequence[Question],
    reviews: Sequence[SearchReview],
    items: Sequence[LabelItem],
    origins: Sequence[Origin],
) -> str:
    """Render the results. Every item must be labeled and unchanged since the search."""
    unlabeled = [item.id for item in items if item.relevant is None]
    if unlabeled:
        raise ValueError(f"faltam {len(unlabeled)} rótulos: {', '.join(unlabeled[:10])}")
    texts = {question.id: question.question for question in questions}
    contents = {review.id: review.content for review in reviews}
    expected = {
        o.item: (texts[o.question_id], contents[o.review_id]) for o in origins if o.item is not None
    }
    if len(items) != len(expected) or {i.id: (i.question, i.review) for i in items} != expected:
        raise ValueError("os itens rotulados não são os mesmos que foram gerados")

    label = {item.id: item.relevant for item in items}
    ranked = sorted(origins, key=lambda origin: origin.rank)
    relevant = {
        q.id: {o.review_id for o in origins if o.question_id == q.id and o.item and label[o.item]}
        for q in questions
    }

    def ranking(question: Question, method: Method) -> list[str]:
        return [o.review_id for o in ranked if (o.question_id, o.method) == (question.id, method)]

    rows = []
    for name, kinds in (
        ("Todas", ("same_words", "different_words")),
        ("Mesmas palavras", ("same_words",)),
        ("Outras palavras", ("different_words",)),
    ):
        group = [q for q in questions if q.kind in kinds]
        for method, method_name in METHOD_NAMES.items():
            result = score({q.id: ranking(q, method) for q in group}, relevant)
            rows.append(
                [
                    name,
                    method_name,
                    ratio(result.hits, result.questions),
                    number(result.mrr),
                    f"{number(result.recall)} ({result.recall_questions} perguntas)",
                ]
            )
    without_answer = [
        [q.question, *(str(len(ranking(q, method))) for method in METHOD_NAMES)]
        for q in questions
        if q.kind == "no_answer"
    ]
    return "\n\n".join(
        [
            table(["Perguntas", "Busca", f"Acerto@{TOP}", f"MRR@{TOP}", f"Recall@{TOP}"], rows),
            f"O recall é relativo aos itens rotulados, que são os {TOP} primeiros de cada busca. "
            "Avaliações relevantes que nenhuma das duas encontrou não entram na conta.",
            "Perguntas sem resposta: quantas avaliações cada busca devolveu mesmo assim.",
            table(["Pergunta", *METHOD_NAMES.values()], without_answer),
        ]
    )


def main() -> int:
    """Command-line entry point."""
    try:
        print(
            build_report(
                Question.load(QUESTIONS_PATH),
                SearchReview.load(REVIEWS_PATH),
                LabelItem.load(LABELS_PATH),
                Origin.load(ORIGIN_PATH),
            )
        )
    except (OSError, ValueError) as exc:
        print(f"Resultado não calculado: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
