"""Files of the support evaluation, and the groups of statements sent in each call."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from pathlib import Path
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import Field

from evals.answers.dataset import FIRST_DAY, load_reviews
from evals.answers.records import (
    QUESTIONS_PATH,
    RUNS_PATH,
    AnswerQuestion,
    CitedMetric,
    JsonRecord,
    final_runs,
    load_runs,
)
from evals.search.records import SearchReview
from mesaiq.application.dtos.answers import Claim, Metric, MetricUnit, Period
from mesaiq.application.dtos.support import ClaimVerdict, Deviation
from mesaiq.domain.entities.review import Review
from mesaiq.infrastructure.ai.gemini_adapter import (
    SUPPORT_PROMPT_VERSION,
    SUPPORT_SYSTEM_INSTRUCTION,
)

SUPPORT_DIR = Path(__file__).parent
HUMAN_LABELS_PATH = SUPPORT_DIR / "test_labels.jsonl"
CLAIMS_PER_CALL = 4
RESTAURANT_ID = uuid5(NAMESPACE_URL, "mesaiq-support-evaluation")

SetName = Literal["dev", "test", "answers"]
HumanAnswer = Literal["s", "n", "?"]


class SupportItem(JsonRecord):
    """One statement about one review. Nothing here says whether it is faithful."""

    id: str
    review: str
    claim: str


class ExpectedLabel(JsonRecord):
    """What the statement was written to be."""

    id: str
    pair: str
    supported: bool
    deviation: Deviation | None
    hard: bool


class HumanLabel(JsonRecord):
    """The answer of the person. The last one of each item counts."""

    id: str
    shown: str  # what was on the screen: a label does not survive a change of the item
    answer: HumanAnswer


class CheckOutcome(StrEnum):
    STARTED = "started"  # written before the call, so that a crash leaves a trace
    CHECKED = "checked"
    FAILED = "failed"  # invalid format or verdicts: final, counts as nothing detected
    UNAVAILABLE = "unavailable"  # no response (HTTP 5xx, timeout, network): may be sent again
    INTERRUPTED = "interrupted"  # quota, key or model: any call would fail


class CheckRun(JsonRecord):
    """One line per event. The file is only appended to, so no failure disappears."""

    batch: str
    fingerprint: str
    model_name: str
    prompt_version: str
    collected_at: str
    outcome: CheckOutcome
    error: str | None = None
    verdicts: list[ClaimVerdict] = Field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    latency_seconds: float = 0


@dataclass(frozen=True)
class Batch:
    """The statements of one call."""

    id: str
    item_ids: list[str]
    claims: list[Claim]

    @property
    def fingerprint(self) -> str:
        """Changes when the instruction, a statement or a source changes."""
        sent = [
            [
                claim.text,
                [[r.rating, r.reviewed_at.isoformat(), r.content] for r in claim.reviews],
                [[m.label, m.display_value, str(m.period)] for m in claim.metrics],
            ]
            for claim in self.claims
        ]
        text = json.dumps([SUPPORT_SYSTEM_INSTRUCTION, sent], ensure_ascii=False)
        return hashlib.sha256(text.encode()).hexdigest()[:16]


def items_path(name: SetName) -> Path:
    return SUPPORT_DIR / f"{name}_items.jsonl"


def expected_path(name: SetName) -> Path:
    return SUPPORT_DIR / f"{name}_expected.jsonl"


def runs_path(name: SetName) -> Path:
    """Each version of the prompt has its own file, so no result is overwritten."""
    return SUPPORT_DIR / f"{name}_runs_{SUPPORT_PROMPT_VERSION}.jsonl"


def review_entity(review: SearchReview) -> Review:
    """The review as the application stores it in the other evaluations."""
    return Review(
        id=uuid5(RESTAURANT_ID, review.id),
        restaurant_id=RESTAURANT_ID,
        source_system="synthetic",
        external_id=review.id,
        rating=review.rating,
        content=review.content,
        reviewed_at=FIRST_DAY + timedelta(days=int(review.id[1:]) - 1),
    )


def _metric(metric: CitedMetric) -> Metric:
    return Metric(
        id=metric.id,
        label=metric.label,
        value=metric.value,
        unit=MetricUnit(metric.unit),
        reviews_counted=metric.reviews_counted,
        period=Period(metric.start_date, metric.end_date),
    )


def pair_batches(items: Sequence[SupportItem]) -> list[Batch]:
    """Groups in the order of the file, which keeps the two items of a review apart."""
    reviews = {review.id: review_entity(review) for review in load_reviews()}
    groups = [items[i : i + CLAIMS_PER_CALL] for i in range(0, len(items), CLAIMS_PER_CALL)]
    return [
        Batch(
            id=f"g{number:02}",
            item_ids=[item.id for item in group],
            claims=[Claim(item.claim, [reviews[item.review]], []) for item in group],
        )
        for number, group in enumerate(groups, start=1)
    ]


def answer_batches() -> list[Batch]:
    """The answers already collected, each in one call as in real use.

    An item is identified by the question and the position of the statement in its answer.
    """
    reviews = {review.id: review_entity(review) for review in load_reviews()}
    final = final_runs(load_runs(RUNS_PATH))
    return [
        Batch(
            id=question.id,
            item_ids=[f"{question.id}.{n}" for n, _ in enumerate(claims, start=1)],
            claims=[
                Claim(c.text, [reviews[i] for i in c.reviews], [_metric(m) for m in c.metrics])
                for c in claims
            ],
        )
        for question in AnswerQuestion.load(QUESTIONS_PATH)
        if (claims := final[question.id].claims)
    ]


def load_batches(name: SetName) -> list[Batch]:
    return (
        answer_batches() if name == "answers" else pair_batches(SupportItem.load(items_path(name)))
    )


def append_line(path: Path, record: JsonRecord) -> None:
    with path.open("a", encoding="utf-8") as file:
        file.write(record.model_dump_json() + "\n")


def load_check_runs(path: Path) -> list[CheckRun]:
    return CheckRun.load(path) if path.exists() else []


def final_checks(runs: Sequence[CheckRun]) -> dict[str, CheckRun]:
    """The run that counts for each group. It is never replaced by a better one."""
    final: dict[str, CheckRun] = {}
    for run in runs:
        if run.outcome in (CheckOutcome.CHECKED, CheckOutcome.FAILED):
            final.setdefault(run.batch, run)
    return final


def check_calls(runs: Sequence[CheckRun]) -> int:
    """Calls already made: each start is followed by one, even if a crash hid its end."""
    return sum(run.outcome == CheckOutcome.STARTED for run in runs)


def shown_hash(item: SupportItem) -> str:
    """Identifies the text of the statement and the review it is about."""
    return hashlib.sha256(f"{item.review}\n{item.claim}".encode()).hexdigest()[:16]


def load_human_labels(path: Path, items: Sequence[SupportItem]) -> dict[str, HumanAnswer]:
    """The last label of each item, ignoring those of a text that has changed since."""
    if not path.exists():
        return {}
    current = {item.id: shown_hash(item) for item in items}
    return {x.id: x.answer for x in HumanLabel.load(path) if current.get(x.id) == x.shown}
