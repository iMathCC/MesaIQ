"""Metrics of the evaluation. Pure functions: nothing here calls the model.

A failed or rejected answer has no prediction (None). It stays in every total: it is wrong
for accuracy, and a miss for the recall of what was expected.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence, Set
from dataclasses import dataclass

from mesaiq.domain.enums import AspectCategory, Sentiment

MIXED = "mixed"
SENTIMENTS = tuple(s.value for s in Sentiment)
CATEGORIES = tuple(c.value for c in AspectCategory)
# The labels separate the waiting time, a category that the system does not have.
LABEL_CATEGORY_MAP = {"wait_time": AspectCategory.OTHER.value}

AspectPair = tuple[str, str]
SentimentCase = tuple[str, str | None]  # (expected, predicted)


@dataclass(frozen=True)
class Score:
    """Counts of one class, with the rates derived from them."""

    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def expected(self) -> int:
        return self.tp + self.fn

    @property
    def predicted(self) -> int:
        return self.tp + self.fp

    @property
    def precision(self) -> float | None:
        """None when nothing was predicted."""
        return self.tp / self.predicted if self.predicted else None

    @property
    def recall(self) -> float | None:
        """None when nothing was expected."""
        return self.tp / self.expected if self.expected else None

    @property
    def f1(self) -> float | None:
        """None when nothing was expected nor predicted."""
        total = 2 * self.tp + self.fp + self.fn
        return 2 * self.tp / total if total else None

    def __add__(self, other: "Score") -> "Score":
        return Score(self.tp + other.tp, self.fp + other.fp, self.fn + other.fn)


@dataclass(frozen=True)
class SentimentReport:
    """Sentiment quality over reviews that are not mixed."""

    total: int
    correct: int
    by_class: dict[str, Score]
    confusion: dict[SentimentCase, int]

    @property
    def accuracy(self) -> float | None:
        return self.correct / self.total if self.total else None

    @property
    def macro_f1(self) -> float | None:
        """Mean F1 of the classes that were expected at least once."""
        values = [s.f1 for s in self.by_class.values() if s.expected and s.f1 is not None]
        return sum(values) / len(values) if values else None


def score_sentiment(cases: Sequence[SentimentCase]) -> SentimentReport:
    """Score (expected, predicted) pairs. "mixed" is not a class of the system."""
    if any(expected not in SENTIMENTS for expected, _ in cases):
        raise ValueError("expected sentiments must be positive, neutral or negative")
    confusion = Counter(cases)
    by_class = {
        name: Score(
            tp=confusion[(name, name)],
            fp=sum(n for (e, p), n in confusion.items() if p == name and e != name),
            fn=sum(n for (e, p), n in confusion.items() if e == name and p != name),
        )
        for name in SENTIMENTS
    }
    return SentimentReport(
        total=len(cases),
        correct=sum(n for (e, p), n in confusion.items() if e == p),
        by_class=by_class,
        confusion=dict(confusion),
    )


def most_common(labels: Iterable[str]) -> str:
    """The class that a naive rule would always answer."""
    return Counter(labels).most_common(1)[0][0]


def label_pairs(aspects: Mapping[str, Sequence[str]]) -> frozenset[AspectPair]:
    """Expected (category, sentiment) pairs, using the categories of the system."""
    return frozenset(
        (LABEL_CATEGORY_MAP.get(category, category), sentiment)
        for category, sentiments in aspects.items()
        for sentiment in sentiments
    )


def score_sets[T](cases: Sequence[tuple[Set[T], Set[T]]]) -> dict[T, Score]:
    """Score (expected, predicted) sets, item by item. Repetitions in a review count once."""
    scores: dict[T, Score] = {}
    for expected, predicted in cases:
        for item in expected | predicted:
            hit = Score(
                tp=int(item in expected and item in predicted),
                fp=int(item not in expected),
                fn=int(item not in predicted),
            )
            scores[item] = scores.get(item, Score()) + hit
    return scores


def score_categories(
    cases: Sequence[tuple[Set[AspectPair], Set[AspectPair]]],
) -> dict[str, Score]:
    """Score only the categories, whatever the sentiment."""
    return score_sets([({c for c, _ in e}, {c for c, _ in p}) for e, p in cases])


def total(scores: Iterable[Score]) -> Score:
    """Sum the counts (micro average)."""
    return sum(scores, Score())
