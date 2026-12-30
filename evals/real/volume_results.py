"""The published numbers of the volume measurement: counts and times, nothing else.

The guard only accepts evals/real/volume_results.json if it fits these models. Their only free
strings are short labels about the computer and the versions, and the names of the queries.
"""

import statistics
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

RESULTS_PATH = Path(__file__).with_name("volume_results.json")
CRITERION_SIZE = 10_000
CRITERION_SECONDS = 1.0
SET_SIZE = 100

# "200", "503", "200 incompleta" or "sem resposta"
type Status = Annotated[
    str, StringConstraints(pattern=r"^(\d{3}|200 incompleta|sem resposta)$", max_length=20)
]
type Label = Annotated[
    str, StringConstraints(pattern=r"^[\w .:,;()+/@=\-]*$", min_length=1, max_length=90)
]
OK = "200"


class Numbers(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RequestSet(Numbers):
    """Requests made one at a time. The times include the ones that failed."""

    planned: int
    done: int
    statuses: dict[Status, int]
    median: float | None
    p95: float | None
    maximum: float | None
    # Set when the time ran out: how long the request that was cut had been waiting.
    cut_after: float | None = None

    @property
    def errors(self) -> int:
        return self.done - self.statuses.get(OK, 0)

    @property
    def meets_criterion(self) -> bool:
        """An error or a set that did not finish is not a pass, however fast it was."""
        return (
            self.done == self.planned
            and self.errors == 0
            and self.p95 is not None
            and self.p95 <= CRITERION_SECONDS
        )


def percentile(values: Sequence[float], percent: int) -> float:
    """Nearest rank: always a time that was really measured."""
    ordered = sorted(values)
    return ordered[max(-(-len(ordered) * percent // 100), 1) - 1]


def summarize(
    outcomes: Sequence[tuple[Status, float]], planned: int, cut_after: float | None = None
) -> RequestSet:
    times = [seconds for _, seconds in outcomes]
    return RequestSet(
        planned=planned,
        done=len(times),
        statuses=dict(sorted(Counter(status for status, _ in outcomes).items())),
        median=round(statistics.median(times), 4) if times else None,
        p95=round(percentile(times, 95), 4) if times else None,
        maximum=round(max(times), 4) if times else None,
        cut_after=None if cut_after is None else round(cut_after, 1),
    )


class StatisticsState(Numbers):
    """What PostgreSQL knew about the tables, read before each moment."""

    tables: int
    tables_without_autovacuum: int
    analyze_runs: int  # manual and automatic
    columns_with_statistics: int
    estimated_reviews: int  # -1 when it never counted them


class Moment(Numbers):
    before: StatisticsState
    searches: RequestSet | None = None
    reports: RequestSet
    after: StatisticsState


class Load(Numbers):
    seconds: float
    calls: int
    peak_mib: int


class VectorLoad(Load):
    slowest_call: float
    fastest_full_call: float | None  # of 500 reviews


class SizeResult(Numbers):
    size: int
    file_mib: float
    imported: Load
    vectors: VectorLoad
    reviews_with_criticism: int
    criticisms: int
    months: int
    first_search: float
    requests_peak_mib: int
    moments: dict[Literal["A", "B"], Moment]


class QueryTimes(Numbers):
    """One method of a repository, called straight, without the API."""

    done: int
    median: float
    maximum: float


class RoadmapResult(Numbers):
    """The slow report noted in the roadmap, with fictional reviews only."""

    size: int
    months: int
    imported: Load
    moments: dict[Literal["A", "B"], Moment]
    # Time of each query of one report, by EXPLAIN ANALYZE.
    query_seconds: dict[Literal["A", "B"], dict[Label, float]]
    # Since the second run. The first one is stored without it, and must stay as it is.
    repository_queries: dict[Literal["A", "B"], dict[Label, QueryTimes]] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class Environment(Numbers):
    processor: Label
    cores: int
    memory_gib: float
    system: Label
    kernel: Label
    python: Label
    postgresql: Label
    pgvector: Label
    shared_buffers: Label
    fastembed: Label
    onnxruntime: Label
    mesaiq: Label
    commit: Label
    load_before: float
    free_memory_gib: float
    upload_limit_mib: int


class Run(Numbers):
    date: Label
    environment: Environment
    sizes: list[SizeResult] = Field(default_factory=list)
    roadmap: RoadmapResult | None = None
    minutes: float | None = None  # only when the run finished


class Results(Numbers):
    """Every run, in order. A repeated measurement never replaces the previous one."""

    runs: list[Run] = Field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "Results":
        return cls.model_validate_json(path.read_bytes()) if path.exists() else cls()

    def save(self, path: Path) -> None:
        path.write_text(self.model_dump_json(indent=2) + "\n", encoding="utf-8")
