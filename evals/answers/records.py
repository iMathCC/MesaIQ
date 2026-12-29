"""Files of the answers evaluation."""

from datetime import date
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, Field

from evals.search.records import Record
from mesaiq.domain.enums import Sentiment

ANSWERS_DIR = Path(__file__).parent
ANALYSES_PATH = ANSWERS_DIR / "analyses.jsonl"
MALICIOUS_REVIEWS_PATH = ANSWERS_DIR / "malicious_reviews.jsonl"
QUESTIONS_PATH = ANSWERS_DIR / "questions.jsonl"
# The trial of each prompt version has its own files. Those of v1 are kept as a record.
SMOKE_QUESTIONS_PATH = ANSWERS_DIR / "smoke_questions_v2.jsonl"
RUNS_PATH = ANSWERS_DIR / "runs.jsonl"
SMOKE_RUNS_PATH = ANSWERS_DIR / "smoke_runs_v2.jsonl"
LABELS_PATH = ANSWERS_DIR / "to_label.jsonl"

# Calls of one question: one to choose the tools and one to write the answer.
CALLS_PER_QUESTION = 4  # two calls, each tried once more if the model does not respond

Kind = Literal["text", "number", "no_answer", "malicious"]
Support = Literal["sim", "parcialmente", "não"]


class JsonRecord(Record):
    """Dates and enums come from JSON as text."""

    model_config = ConfigDict(strict=False)


class FixedAnalysis(JsonRecord):
    review_id: str
    sentiment: Sentiment
    aspects: list[str]  # "category:sentiment"


class ExpectedMetric(JsonRecord):
    metric: str  # without the prefix of the tool call, as in "average_rating"
    value: float
    start_date: date | None
    end_date: date | None


class AnswerQuestion(JsonRecord):
    id: str
    kind: Kind
    restaurant: str
    question: str
    status: Literal["answered", "no_data"]
    # Every group is needed; within a group, any alternative is enough.
    expected: list[list[ExpectedMetric]]
    must_cite: list[str]


class CitedMetric(JsonRecord):
    id: str
    label: str
    value: float
    unit: str
    reviews_counted: int
    start_date: date | None
    end_date: date | None


class RunClaim(JsonRecord):
    text: str
    reviews: list[str]  # identifiers of the review files
    metrics: list[CitedMetric]


class Outcome(StrEnum):
    """What happened to one attempt."""

    STARTED = "started"  # written before the calls, so that a crash leaves a trace
    ANSWERED = "answered"
    NO_DATA = "no_data"
    REFUSED = "refused"  # by the checks of the server
    FAILED = "failed"  # timeout, server error or local failure
    INTERRUPTED = "interrupted"  # quota, key or model: any call would fail


class Run(JsonRecord):
    """One line per event. The file is only appended to, so no failure disappears."""

    question_id: str
    model_name: str
    prompt_version: str
    collected_at: str
    outcome: Outcome
    calls: int
    error: str | None = None
    drafted: bool = False  # the model wrote an answer, accepted or not
    tools: list[str] = Field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    latency_seconds: float = 0
    claims: list[RunClaim] = Field(default_factory=list)
    # What the model wrote when the server refused it. Never shown to a user.
    refused_claims: list[str] = Field(default_factory=list)


class ClaimLabel(JsonRecord):
    """What the labeler sees."""

    id: str
    question: str
    claim: str
    sources: list[str]
    supported: Support | None


def append_run(path: Path, run: Run) -> None:
    with path.open("a", encoding="utf-8") as file:
        file.write(run.model_dump_json() + "\n")


def load_runs(path: Path) -> list[Run]:
    return Run.load(path) if path.exists() else []


def final_runs(runs: list[Run]) -> dict[str, Run]:
    """The run that counts for each question. It is never replaced by a better one."""
    final: dict[str, Run] = {}
    for run in runs:
        if run.outcome not in (Outcome.STARTED, Outcome.INTERRUPTED):
            final.setdefault(run.question_id, run)
    return final


def unfinished_runs(runs: list[Run]) -> list[Run]:
    """Attempts that a crash cut short: a start that is not followed by its own end."""
    unfinished = []
    for index, run in enumerate(runs):
        following = runs[index + 1] if index + 1 < len(runs) else None
        if run.outcome == Outcome.STARTED and (
            following is None or following.outcome == Outcome.STARTED
        ):
            unfinished.append(run)
    return unfinished


def calls_used(runs: list[Run]) -> int:
    """Calls already made. An unfinished attempt counts as the most it may have made."""
    return sum(run.calls for run in runs) + CALLS_PER_QUESTION * len(unfinished_runs(runs))
