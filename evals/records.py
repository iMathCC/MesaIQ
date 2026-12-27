"""Labels and saved answers used by the evaluation."""

import json
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from mesaiq.application.dtos.analysis import AnalysisResult

EVALS_DIR = Path(__file__).parent
LABELS_PATH = EVALS_DIR / "reviews_labeled.jsonl"
RESULTS_DIR = EVALS_DIR / "results"


class LabeledReview(BaseModel):
    """A review with the expected answer. ``sentiment`` may be "mixed"."""

    model_config = ConfigDict(frozen=True)

    id: str
    content: str
    sentiment: str
    aspects: dict[str, list[str]]
    uncertain: bool
    aspects_adjusted_by_ai: bool


class Outcome(StrEnum):
    """What the application would do with the answer."""

    COMPLETED = "completed"
    REJECTED = "rejected"  # answered, but failed the checks made before saving
    FAILED = "failed"  # no usable answer: provider error or invalid schema


class Answer(BaseModel):
    """One saved answer of the model. Rejected answers are kept for inspection."""

    review_id: str
    provider_name: str
    model_name: str
    prompt_version: str
    collected_at: str
    latency_seconds: float
    outcome: Outcome
    error: str | None = None
    evidence_total: int = 0
    evidence_rejected: int = 0
    response: AnalysisResult | None = None

    @property
    def accepted(self) -> AnalysisResult | None:
        """The analysis the application would have stored, if any."""
        return self.response if self.outcome == Outcome.COMPLETED else None


def load_labels(path: Path = LABELS_PATH) -> list[LabeledReview]:
    """Read the labels, in file order."""
    lines = path.read_text(encoding="utf-8").split("\n")
    return [LabeledReview.model_validate_json(line) for line in lines if line.strip()]


def results_path(model_name: str, prompt_version: str) -> Path:
    """Each model and prompt version has its own file, so answers are never mixed."""
    return RESULTS_DIR / f"{model_name}_{prompt_version}.jsonl"


def load_answers(path: Path) -> dict[str, Answer]:
    """Read the saved answers by review id."""
    if not path.exists():
        return {}
    answers: dict[str, Answer] = {}
    # Not splitlines(): it also breaks at U+2028 and others, which may be inside an answer.
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), start=1):
        if not line:
            continue
        answer = Answer.model_validate_json(line)
        if answer.review_id in answers:
            raise ValueError(f"{path.name}, line {number}: duplicate answer {answer.review_id}")
        answers[answer.review_id] = answer
    return answers


def append_answer(path: Path, answer: Answer) -> None:
    """Save one answer immediately."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(answer.model_dump(mode="json"), ensure_ascii=False)
    with path.open("a", encoding="utf-8") as file:
        file.write(line + "\n")
