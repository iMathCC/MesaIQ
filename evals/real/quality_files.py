"""Files of the search quality evaluation.

The queue has real texts and stays in a private folder, out of Git. The results have only
questions, answers by position and counts, and are the only file that goes to the repository.
"""

import hashlib
import json
import os
import re
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from evals.real.prepare import private_folder, refuse_repository
from evals.real.source import SourceError
from evals.search.records import TOP, Method

FOLDER = Path("~/dados/zomato/qualidade")
QUEUE, ORIGIN, ANSWERS = "itens.json", "origem.json", "respostas.json"
EARLIER = "respostas-antes-da-mudanca.json"  # copy made before the reading stopped being whole
QUESTIONS_PATH = Path(__file__).with_name("quality_questions.md")
RESULTS_PATH = Path(__file__).with_name("quality_results.json")
RESTAURANTS, QUESTIONS_EACH = 3, 10
MAX_NEW_ANSWERS = 100  # besides the ones given before the rules changed

Answer = Literal["s", "n", "?"]
Unread = Literal["-"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Questions ------------------------------------------------------------------------------


class Question(_Model):
    restaurant: int
    number: int
    text: str


def read_questions(path: Path = QUESTIONS_PATH) -> list[Question]:
    questions: list[Question] = []
    restaurant = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if heading := re.fullmatch(r"## Restaurante (\d+)", line):
            restaurant = int(heading[1])
        elif item := re.fullmatch(r"(\d+)\. (.+)", line):
            questions.append(Question(restaurant=restaurant, number=int(item[1]), text=item[2]))
    expected = [(r, n) for r in range(1, RESTAURANTS + 1) for n in range(1, QUESTIONS_EACH + 1)]
    if [(q.restaurant, q.number) for q in questions] != expected:
        raise SourceError("o arquivo de perguntas não tem 10 perguntas para cada restaurante")
    return questions


# --- Private files --------------------------------------------------------------------------


class QueueItem(_Model):
    """What the labeler sees. Nothing here tells the search, the position or a repetition."""

    id: int
    question: str
    text: str

    def fingerprint(self) -> str:
        shown = json.dumps([self.question, self.text], ensure_ascii=False)
        return hashlib.sha256(shown.encode()).hexdigest()


class Queue(_Model):
    fictional: bool
    items: list[QueueItem]


class Found(_Model):
    """One result of one search. ``question`` is the position in the list of questions."""

    question: int
    method: Method
    rank: int = Field(ge=1, le=TOP)
    item: int


class Origin(_Model):
    fictional: bool
    date: str
    commit: str
    reviews: int
    found: list[Found]
    repeats: dict[int, int]  # item shown again -> the item shown first
    fingerprints: dict[int, str]


class Given(_Model):
    shown: str  # fingerprint of what was on the screen
    answer: Answer


class Answers(_Model):
    given: dict[int, Given] = {}


def open_folder(folder: Path) -> Path:
    folder = folder.expanduser()
    refuse_repository(folder)
    private_folder(folder)
    return folder


def write_private(path: Path, record: BaseModel) -> None:
    write_private_bytes(path, record.model_dump_json(indent=1).encode())


def write_private_bytes(path: Path, content: bytes) -> None:
    """Replace the file at once: a failure leaves the old one whole."""
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.unlink(missing_ok=True)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as file:
        file.write(content)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


def read_private[T: BaseModel](path: Path, kind: type[T]) -> T:
    if not path.is_file():
        raise SourceError(f"falta o arquivo {path.name}")
    try:
        return kind.model_validate_json(path.read_bytes())
    except ValueError:  # its message would quote the content
        raise SourceError(f"o arquivo {path.name} não está no formato esperado") from None


def read_answers(folder: Path) -> dict[int, Given]:
    path = folder / ANSWERS
    return dict(read_private(path, Answers).given) if path.exists() else {}


def keep_earlier_answers(folder: Path) -> None:
    """Copy the answers once, before the first change. The copy is never replaced."""
    if (folder / EARLIER).exists():
        return
    if (folder / ANSWERS).exists():
        write_private_bytes(folder / EARLIER, (folder / ANSWERS).read_bytes())
    else:
        write_private(folder / EARLIER, Answers())


def read_earlier_answers(folder: Path, given: Mapping[int, Given]) -> dict[int, Given]:
    """What was answered before the rules changed, which does not count for the limit."""
    earlier = dict(read_private(folder / EARLIER, Answers).given)
    if any(given.get(item) != answer for item, answer in earlier.items()):
        raise SourceError("uma resposta de antes da mudança das regras sumiu ou mudou")
    return earlier


# --- Published file -------------------------------------------------------------------------


class QuestionResult(_Model):
    """The answer to each result of each search, best first. "-" is a position not read."""

    restaurant: int = Field(ge=1, le=RESTAURANTS)
    number: int = Field(ge=1, le=QUESTIONS_EACH)
    text: str
    answers: dict[Method, Annotated[list[Answer | Unread], Field(max_length=TOP)]]


class Results(_Model):
    """No field accepts a free text: the questions must be the ones of the repository."""

    date: Annotated[str, StringConstraints(pattern=r"^\d{2}/\d{2}/\d{4}$")]
    commit: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{12}$")]
    reviews: int
    items: int  # different ones, found by any of the searches
    earlier_answers: int
    new_answers: int = Field(ge=0, le=MAX_NEW_ANSWERS)
    questions: list[QuestionResult]

    @model_validator(mode="after")
    def _known_questions(self) -> Self:
        found = [(q.restaurant, q.number, q.text) for q in self.questions]
        if found != [(q.restaurant, q.number, q.text) for q in read_questions()]:
            raise ValueError("as perguntas não são as do repositório")
        if any(set(question.answers) != {"semantic", "text"} for question in self.questions):
            raise ValueError("falta uma das buscas")
        return self


# --- Command line ---------------------------------------------------------------------------


def run_quietly(work: Callable[[], None]) -> int:
    """An unexpected error shows only its type: its message could carry a text."""
    try:
        work()
    except SourceError as exc:
        print(f"Erro: {exc}.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrompido.", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Erro {type(exc).__name__}.", file=sys.stderr)
        return 1
    return 0


def check_unchanged(queue: Queue, origin: Origin) -> None:
    """Every text and question must be the one that the searches found."""
    now: Mapping[int, str] = {item.id: item.fingerprint() for item in queue.items}
    if queue.fictional != origin.fictional or now != origin.fingerprints:
        raise SourceError("os itens não são os mesmos que as buscas trouxeram")
