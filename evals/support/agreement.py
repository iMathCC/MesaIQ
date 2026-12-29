"""Compare the labels of the person with the expected ones. Needs no collection.

    uv run python -m evals.support.agreement

The test set is only collected if this is complete and within the limit.
"""

import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from evals.report import ratio, table
from evals.support.records import (
    HUMAN_LABELS_PATH,
    ExpectedLabel,
    HumanAnswer,
    SupportItem,
    expected_path,
    items_path,
    load_human_labels,
)

MAX_PROBLEMS = 8  # of the 80 items: opposite labels plus doubts


@dataclass(frozen=True)
class Agreement:
    """Ids of the items, by how the person labeled them."""

    agreed: list[str]
    opposite: list[str]
    doubts: list[str]

    @property
    def valid(self) -> bool:
        """Whether the test set is clear enough to measure the check."""
        return len(self.opposite) + len(self.doubts) <= MAX_PROBLEMS


def compare(expected: Sequence[ExpectedLabel], human: Mapping[str, HumanAnswer]) -> Agreement:
    """Refuses incomplete labels."""
    labels = {label.id: label for label in expected}
    if missing := [i for i in labels if i not in human]:
        raise ValueError(f"faltam {len(missing)} rótulos da pessoa")
    agreed = [i for i, label in labels.items() if human[i] == ("s" if label.supported else "n")]
    doubts = [i for i in labels if human[i] == "?"]
    opposite = [i for i in labels if i not in agreed and i not in doubts]
    return Agreement(agreed, opposite, doubts)


def load_agreement() -> Agreement:
    """The agreement on the current test set."""
    items = SupportItem.load(items_path("test"))
    expected = ExpectedLabel.load(expected_path("test"))
    return compare(expected, load_human_labels(HUMAN_LABELS_PATH, items))


def agreement_report(agreement: Agreement) -> str:
    """Counts and the items to review."""
    opposite, doubts = agreement.opposite, agreement.doubts
    total = len(agreement.agreed) + len(opposite) + len(doubts)
    return "\n\n".join(
        [
            table(
                ["Rótulo da pessoa", "Resultado"],
                [
                    ["Igual ao esperado", ratio(len(agreement.agreed), total)],
                    ["Contrário ao esperado", ratio(len(opposite), total)],
                    ["Dúvida", ratio(len(doubts), total)],
                ],
            ),
            f"Contrários: {', '.join(opposite) or 'nenhum'}. "
            f"Dúvidas: {', '.join(doubts) or 'nenhuma'}.",
            f"Contrários e dúvidas: {len(opposite) + len(doubts)}, com limite de {MAX_PROBLEMS}. "
            + (
                "O teste é válido e pode ser coletado."
                if agreement.valid
                else "**O teste não é válido:** corrija ou troque esses itens e rotule-os de novo."
            ),
        ]
    )


def main() -> int:
    """Command-line entry point."""
    try:
        agreement = load_agreement()
    except (OSError, ValueError) as exc:
        print(f"Concordância não calculada: {exc}", file=sys.stderr)
        return 1
    print(agreement_report(agreement))
    return 0 if agreement.valid else 1


if __name__ == "__main__":
    sys.exit(main())
