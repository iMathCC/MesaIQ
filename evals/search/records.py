"""Files of the search evaluation."""

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict

SEARCH_DIR = Path(__file__).parent
REVIEWS_PATH = SEARCH_DIR / "reviews.jsonl"
QUESTIONS_PATH = SEARCH_DIR / "questions.jsonl"
LABELS_PATH = SEARCH_DIR / "to_label.jsonl"
ORIGIN_PATH = SEARCH_DIR / "origin.jsonl"

TOP = 5
Method = Literal["semantic", "text"]
METHODS: tuple[Method, ...] = ("semantic", "text")


class Record(BaseModel):
    """One line of a JSONL file."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    @classmethod
    def load(cls, path: Path) -> list[Self]:
        lines = path.read_text(encoding="utf-8").split("\n")
        return [cls.model_validate_json(line) for line in lines if line.strip()]


class SearchReview(Record):
    id: str
    restaurant: str
    rating: int
    content: str


class Question(Record):
    id: str
    restaurant: str
    question: str
    kind: Literal["same_words", "different_words", "no_answer"]
    key_terms: list[str]


class LabelItem(Record):
    """What the labeler sees: nothing about method, position or score."""

    id: str
    question: str
    review: str
    relevant: bool | None


class Origin(Record):
    """One result of one method. ``item`` is null for questions without an answer."""

    question_id: str
    method: Method
    rank: int
    review_id: str
    score: float
    item: str | None


def save(path: Path, records: Iterable[Record]) -> None:
    lines = [json.dumps(r.model_dump(mode="json"), ensure_ascii=False) + "\n" for r in records]
    path.write_text("".join(lines), encoding="utf-8")
