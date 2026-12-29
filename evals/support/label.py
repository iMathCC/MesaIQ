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
    done = load_human_labels(path)
    position = next((i for i, item in enumerate(items) if item.id not in done), len(items))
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
            append_line(path, HumanLabel.model_validate({"id": item.id, "answer": answer}))
            position += 1
        else:
            show("Responda s, n, ?, v ou q.")
    return len({item.id for item in items} - set(load_human_labels(path)))


def main() -> int:
    """Command-line entry point."""
    items = SupportItem.load(items_path("test"))
    remaining = label(items, {review.id: review for review in load_reviews()}, HUMAN_LABELS_PATH)
    print(f"\nFaltam {remaining} de {len(items)}. As respostas estão em {HUMAN_LABELS_PATH.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
