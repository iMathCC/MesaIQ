"""Write the file for a person to say whether the sources support each claim.

uv run python -m evals.answers.label
"""

import random
import sys
from collections.abc import Mapping, Sequence

from evals.answers.dataset import load_reviews
from evals.answers.records import (
    LABELS_PATH,
    QUESTIONS_PATH,
    RUNS_PATH,
    AnswerQuestion,
    CitedMetric,
    ClaimLabel,
    Run,
    final_runs,
    load_runs,
)
from evals.search.records import SearchReview, save

SHUFFLE_SEED = 20261227
_UNITS = {"percent": "%", "average": "", "count": ""}


def _describe_metric(metric: CitedMetric) -> str:
    period = ""
    if metric.start_date or metric.end_date:
        period = f", de {metric.start_date or 'início'} a {metric.end_date or 'hoje'}"
    value = f"{metric.value:g}{_UNITS[metric.unit]}"
    return f"{metric.label}: {value} ({metric.reviews_counted} avaliações na conta{period})"


def build_labels(
    questions: Sequence[AnswerQuestion],
    reviews: Mapping[str, SearchReview],
    runs: Sequence[Run],
    seed: int = SHUFFLE_SEED,
) -> list[ClaimLabel]:
    """One item per claim shown to a user, in random order and without the kind of question."""
    missing = [q.id for q in questions if q.id not in final_runs(list(runs))]
    if missing:
        raise ValueError(f"faltam {len(missing)} perguntas: {', '.join(missing[:10])}")
    final = final_runs(list(runs))
    found = [
        (
            question.question,
            claim.text,
            [f"Nota {reviews[i].rating}: {reviews[i].content}" for i in claim.reviews]
            + [_describe_metric(metric) for metric in claim.metrics],
        )
        for question in questions
        for claim in final[question.id].claims
    ]
    random.Random(seed).shuffle(found)  # noqa: S311 - reproducibility, not security
    return [
        ClaimLabel(id=f"c{index:03}", question=q, claim=claim, sources=sources, supported=None)
        for index, (q, claim, sources) in enumerate(found, start=1)
    ]


def main() -> int:
    """Command-line entry point."""
    if LABELS_PATH.exists():
        print(f"{LABELS_PATH.name} já existe e pode ter rótulos. Nada foi feito.", file=sys.stderr)
        return 1
    try:
        labels = build_labels(
            AnswerQuestion.load(QUESTIONS_PATH),
            {review.id: review for review in load_reviews()},
            load_runs(RUNS_PATH),
        )
    except ValueError as exc:
        print(f"Arquivo não gerado: {exc}.", file=sys.stderr)
        return 1
    save(LABELS_PATH, labels)
    print(f"{len(labels)} afirmações para rotular em {LABELS_PATH.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
