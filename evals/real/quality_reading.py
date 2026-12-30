"""Which item has to be read next, when each list stops at its first useful review.

A list has the results of one search for one question, best first. The rules, and why they
changed before any result, are in evals/real/README.md.
"""

import random
from collections import defaultdict
from collections.abc import Mapping, Sequence

from evals.real.quality_files import Found, Given
from evals.search.records import TOP, Method

SEED = "mesaiq-1.3-qualidade-leitura"

# (position of the question, search) -> items, best first.
type Lists = Mapping[tuple[int, Method], Sequence[int]]


def lists_of(found: Sequence[Found]) -> Lists:
    """Only the lists with some result. The items shown again in the end are in none."""
    lists: defaultdict[tuple[int, Method], list[int]] = defaultdict(list)
    for result in sorted(found, key=lambda result: result.rank):
        lists[result.question, result.method].append(result.item)
    return lists


def is_open(items: Sequence[int], given: Mapping[int, Given]) -> bool:
    """No useful review is known, in any position, and there is something left to read."""
    known = [given[item].answer for item in items if item in given]
    return "s" not in known and len(known) < len(items)


class Reading:
    """The order of each round depends only on the seed: the first position of every list, then
    the second, and so on. An answer changes only which items are still needed."""

    def __init__(self, found: Sequence[Found]) -> None:
        self._lists = lists_of(found)
        self._rounds: list[list[int]] = []
        for rank in range(TOP):
            order = sorted({items[rank] for items in self._lists.values() if len(items) > rank})
            random.Random(f"{SEED}-{rank}").shuffle(order)  # noqa: S311 - only reproducibility
            self._rounds.append(order)

    def next_item(self, given: Mapping[int, Given]) -> int | None:
        """None when no list has anything left to read."""
        still_open = [items for items in self._lists.values() if is_open(items, given)]
        for rank, order in enumerate(self._rounds):
            needed = {items[rank] for items in still_open if len(items) > rank} - set(given)
            if needed:
                return next(item for item in order if item in needed)
        return None


def new_answers(given: Mapping[int, Given], earlier: Mapping[int, Given]) -> int:
    return len(set(given) - set(earlier))
