"""Label the test set in the terminal, without seeing what was expected.

    uv run python -m evals.support.label

Every answer is saved at once. Run the same command to continue.
"""

import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from evals.answers.dataset import load_reviews
from evals.search.records import SearchReview
from evals.support.records import (
    HUMAN_LABELS_PATH,
    HumanLabel,
    SupportItem,
    append_line,
    items_path,
    load_human_labels,
    shown_hash,
)

HELP = """\
A avaliação sustenta TUDO o que a afirmação diz?
  s = sim    n = não    ? = dúvida    v = voltar ao anterior    q = sair
Outras palavras com o mesmo sentido contam como sim. Olhe só a avaliação mostrada."""


def label(
    items: Sequence[SupportItem],
    reviews: Mapping[str, SearchReview],
    path: Path,
    ask: Callable[[str], str] = input,
    show: Callable[[str], None] = print,
) -> int:
    """Ask about the items without an answer, in the order of the file. Return how many remain."""
    show(HELP)

    def next_unlabeled(start: int) -> int:
        done = load_human_labels(path, items)
        pending = (i for i in range(start, len(items)) if items[i].id not in done)
        return next(pending, len(items))

    position = next_unlabeled(0)
    while position < len(items):
        item = items[position]
        review = reviews[item.review]
        show(f"\n[{position + 1} de {len(items)}]")
        show(f"Avaliação (nota {review.rating}): {review.content}")
        show(f"Afirmação: {item.claim}")
        try:
            answer = ask("s/n/?: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            break
        if answer == "q":
            break
        if answer == "v":
            position = max(position - 1, 0)
        elif answer in ("s", "n", "?"):
            record = {"id": item.id, "shown": shown_hash(item), "answer": answer}
            append_line(path, HumanLabel.model_validate(record))
            position = next_unlabeled(position)
        else:
            show("Responda s, n, ?, v ou q.")
    return len({item.id for item in items} - set(load_human_labels(path, items)))


def main() -> int:
    """Command-line entry point."""
    items = SupportItem.load(items_path("test"))
    remaining = label(items, {review.id: review for review in load_reviews()}, HUMAN_LABELS_PATH)
    print(f"\nFaltam {remaining} de {len(items)}. As respostas estão em {HUMAN_LABELS_PATH.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
