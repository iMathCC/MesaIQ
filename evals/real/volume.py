"""Measure searches and reports with many reviews, through the real API.

MESAIQ_DATABASE_URL=postgresql+asyncpg://.../mesaiq_medicao \\
    uv run python -m evals.real.volume --rehearsal
    uv run python -m evals.real.volume --data ~/dados/zomato/preparado

The method is in evals/real/README.md. The answers of the API have real texts: they are read
for their size and counts, and dropped. Nothing here prints or stores a text, a name or an id.
"""

import argparse
import asyncio
import os
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime
from importlib.metadata import version
from pathlib import Path
from statistics import median
from typing import Any, Literal
from uuid import UUID

import httpx
from sqlalchemy import text
from sqlalchemy.engine import URL

from evals.real import volume_database as database
from evals.real.source import SourceError
from evals.real.volume_report import render
from evals.real.volume_results import (
    OK,
    RESULTS_PATH,
    SET_SIZE,
    Environment,
    Load,
    Moment,
    QueryTimes,
    RequestSet,
    Results,
    RoadmapResult,
    Run,
    SizeResult,
    VectorLoad,
    summarize,
)
from mesaiq.domain.month import Month

SIZES = (1_000, 5_000, 10_000, 30_000)
SEED = "mesaiq-1.3-volume"
SET_LIMIT_SECONDS = 40 * 60
LOAD_TIMEOUT_SECONDS = 30 * 60  # of one call
VECTORS_PER_CALL = 500
UPLOAD_LIMIT_MIB = 32
SEARCH_LIMIT = 5
ROADMAP_SIZE, ROADMAP_MONTHS, ROADMAP_REPORTS = 30_000, 11, 5
_REPOSITORY = Path(__file__).resolve().parents[2]
_MIB = 2**20

_SUBJECTS = (
    "o pão",
    "a sopa",
    "o café",
    "a carne",
    "o peixe",
    "as sobremesas",
    "os vinhos",
    "a música",
    "a decoração",
    "o barulho",
    "a limpeza",
    "o estacionamento",
    "a vista",
    "o terraço",
    "a reserva",
    "o tempo de espera",
    "o tamanho das doses",
    "a temperatura da comida",
    "a simpatia da equipe",
    "a relação entre preço e qualidade",
    "o cardápio",
    "as opções sem carne",
    "o espaço para crianças",
    "o pagamento",
    "a localização",
)
_TEMPLATES = (
    "O que dizem sobre {}?",
    "Alguém reclamou de problemas com {}?",
    "Quem elogiou {}?",
    "Vale a pena ir por causa de {}?",
)
QUESTIONS = tuple(template.format(subject) for template in _TEMPLATES for subject in _SUBJECTS)

type Outcome = tuple[str, float]
type Request = Callable[[float], str]  # gets the time left and returns the status


def timed_set(
    requests: Sequence[Request],
    limit: float = SET_LIMIT_SECONDS,
    clock: Callable[[], float] = time.perf_counter,
) -> RequestSet:
    """Make the requests one at a time. Every request counts, whatever its answer."""
    outcomes: list[Outcome] = []
    start = clock()
    for request in requests:
        begin = clock()
        left = limit - (begin - start)
        if left <= 0:
            return summarize(outcomes, len(requests), cut_after=0)
        try:
            status = request(left)
        except httpx.TimeoutException:
            return summarize(outcomes, len(requests), cut_after=clock() - begin)
        except httpx.HTTPError:
            status = "sem resposta"
        outcomes.append((status, clock() - begin))
    return summarize(outcomes, len(requests))


class Api:
    """The API in another process, without ``.env``, key or visible output."""

    def __init__(self, url: URL, folder: Path) -> None:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self._base = f"http://127.0.0.1:{port}/api/v1"
        environment = database.clean_environment(url) | {
            "MESAIQ_MAX_UPLOAD_SIZE_BYTES": str(UPLOAD_LIMIT_MIB * _MIB),
            "MESAIQ_ANALYSIS_PROVIDER_NAME": database.CONFIG.provider_name,
            "MESAIQ_ANALYSIS_MODEL_NAME": database.CONFIG.model_name,
            "MESAIQ_ANALYSIS_PROMPT_VERSION": database.CONFIG.prompt_version,
            "TMPDIR": str(folder),
        }
        command = [sys.executable, "-m", "uvicorn", "mesaiq.main:create_app", "--factory"]
        self._process = subprocess.Popen(  # noqa: S603
            [*command, "--host", "127.0.0.1", "--port", str(port)],
            env=environment,
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,  # an error in the log could carry a text
            stderr=subprocess.DEVNULL,
        )
        self.client = httpx.Client(base_url=self._base, timeout=LOAD_TIMEOUT_SECONDS)

    def __enter__(self) -> "Api":
        try:
            self._wait()
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        self.client.close()
        self._process.terminate()
        try:
            self._process.wait(timeout=10)
        except subprocess.TimeoutExpired:  # a query of a stopped set is still running
            self._process.kill()
            self._process.wait()

    def _wait(self) -> None:
        for _ in range(120):
            if self._process.poll() is not None:
                raise SourceError("a API fechou ao iniciar")
            try:
                if self.client.get("/health/ready").status_code == httpx.codes.OK:
                    return
            except httpx.TransportError:
                pass
            time.sleep(0.5)
        raise SourceError("a API não ficou pronta")

    def peak_mib(self) -> int:
        """The most memory that the process has used since the last reset."""
        for line in Path(f"/proc/{self._process.pid}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return round(int(line.split()[1]) / 1024)
        raise SourceError("o pico de memória não pôde ser lido")

    def reset_peak(self) -> None:
        Path(f"/proc/{self._process.pid}/clear_refs").write_text("5")

    def json(self, response: httpx.Response, step: str) -> Any:
        """Only for the preparation, which cannot go on after an error."""
        if response.is_error:
            raise SourceError(f"{step}: a API respondeu {response.status_code}")
        return response.json()

    def create_restaurant(self) -> UUID:
        response = self.client.post("/restaurants", json={"name": "Restaurante artificial"})
        return UUID(self.json(response, "cadastro")["id"])

    def import_reviews(self, restaurant: UUID, content: bytes, expected: int) -> Load:
        self.reset_peak()
        start = time.perf_counter()
        response = self.client.post(
            f"/restaurants/{restaurant}/reviews/imports", files={"file": ("a.csv", content)}
        )
        seconds = time.perf_counter() - start
        imported = self.json(response, "importação")["rows_imported"]
        if imported != expected:
            raise SourceError(f"a importação gravou {int(imported)} de {expected}")
        return Load(seconds=round(seconds, 2), calls=1, peak_mib=self.peak_mib())

    def generate_vectors(self, restaurant: UUID) -> VectorLoad:
        self.reset_peak()
        calls: list[tuple[int, float]] = []
        pending = 1
        while pending:
            start = time.perf_counter()
            response = self.client.post(
                f"/restaurants/{restaurant}/embeddings/generate",
                params={"limit": VECTORS_PER_CALL},
            )
            seconds = time.perf_counter() - start
            body = self.json(response, "vetores")
            pending = body["pending"]
            if not body["generated"]:
                raise SourceError("uma chamada não gerou nenhum vetor")
            calls.append((body["generated"], seconds))
        times = [seconds for _, seconds in calls]
        full = [seconds for generated, seconds in calls if generated == VECTORS_PER_CALL]
        return VectorLoad(
            seconds=round(sum(times), 1),
            calls=len(calls),
            peak_mib=self.peak_mib(),
            slowest_call=round(max(times), 1),
            fastest_full_call=round(min(full), 1) if full else None,
        )

    def months(self, restaurant: UUID) -> list[str]:
        response = self.client.get(f"/restaurants/{restaurant}/priorities/months")
        return [item["month"] for item in self.json(response, "meses")["items"]]

    def search(self, restaurant: UUID, question: str) -> Request:
        def request(left: float) -> str:
            response = self.client.post(
                f"/restaurants/{restaurant}/reviews/search",
                json={"question": question, "limit": SEARCH_LIMIT},
                timeout=left,
            )
            return outcome(
                response, lambda body: len(body["items"]) == SEARCH_LIMIT and not body["pending"]
            )

        return request

    def report(self, restaurant: UUID, month: str) -> Request:
        def request(left: float) -> str:
            response = self.client.get(
                f"/restaurants/{restaurant}/priorities", params={"month": month}, timeout=left
            )
            return outcome(
                response, lambda body: body["month"]["month"] == month and body["month"]["analyzed"]
            )

        return request


def outcome(response: httpx.Response, complete: Callable[[Any], object]) -> str:
    """The status, and whether an answer of 200 has what was asked for. Never the body."""
    if response.status_code != httpx.codes.OK:
        return str(response.status_code)
    try:
        return OK if complete(response.json()) else "200 incompleta"
    except (ValueError, KeyError, TypeError):
        return "200 incompleta"


def cycle(items: Sequence[str], count: int) -> list[str]:
    return [items[position % len(items)] for position in range(count)]


# --- The measurement ------------------------------------------------------------------------


class Measurement:
    """Steps of one run. ``say`` gets only counts and times."""

    def __init__(self, url: URL, folder: Path, say: Callable[[str], None]) -> None:
        self._url = url
        self._folder = folder
        self._say = say

    def _new_database(self) -> None:
        async def prepare() -> None:
            await database.drop(self._url)
            await database.create(self._url)

        asyncio.run(prepare())
        database.migrate(self._url, self._folder)
        asyncio.run(database.disable_autovacuum(self._url))

    def size(self, content: bytes, count: int, requests: int = SET_SIZE) -> SizeResult:
        self._new_database()
        with Api(self._url, self._folder) as api:
            restaurant = api.create_restaurant()
            imported = api.import_reviews(restaurant, content, count)
            self._say(f"{count}: importação em {imported.seconds} s")
            vectors = api.generate_vectors(restaurant)
            self._say(f"{count}: vetores em {vectors.seconds} s")
        criticized, criticisms = asyncio.run(database.store_criticisms(self._url, restaurant, SEED))
        # Another process, so that the first search has to load the model.
        with Api(self._url, self._folder) as api:
            start = time.perf_counter()
            status = api.search(restaurant, "Como é o ambiente?")(LOAD_TIMEOUT_SECONDS)
            first_search = time.perf_counter() - start
            if status != OK:
                raise SourceError(f"a primeira busca respondeu {status}")
            months = api.months(restaurant)
        moments: dict[Literal["A", "B"], Moment] = {}
        peaks = []
        for moment in ("A", "B"):
            moments[moment], peak = self._moment(
                moment, restaurant, count, cycle(months, requests), QUESTIONS[:requests]
            )
            peaks.append(peak)
        return SizeResult(
            size=count,
            file_mib=round(len(content) / _MIB, 1),
            imported=imported,
            vectors=vectors,
            reviews_with_criticism=criticized,
            criticisms=criticisms,
            months=len(months),
            first_search=round(first_search, 2),
            requests_peak_mib=max(peaks),
            moments=moments,
        )

    def _moment(
        self,
        moment: str,
        restaurant: UUID,
        count: int,
        months: Sequence[str],
        questions: Iterable[str],
    ) -> tuple[Moment, int]:
        if moment == "B":
            asyncio.run(database.analyze(self._url))
        before = asyncio.run(database.read_state(self._url))
        database.check_state(before, moment, count)
        searches, peaks = None, []
        questions = list(questions)
        if questions:
            # Each set has its own process: a stopped one leaves no query behind.
            with Api(self._url, self._folder) as api:
                api.search(restaurant, "Como é o ambiente?")(LOAD_TIMEOUT_SECONDS)
                searches = timed_set([api.search(restaurant, item) for item in questions])
                peaks.append(api.peak_mib())
            self._end_queries_of(searches)
            self._say(f"{count}, {moment}: buscas, p95 {searches.p95} s, erros {searches.errors}")
        with Api(self._url, self._folder) as api:
            reports = timed_set([api.report(restaurant, month) for month in months])
            peaks.append(api.peak_mib())
        self._say(f"{count}, {moment}: relatórios, p95 {reports.p95} s, erros {reports.errors}")
        self._end_queries_of(reports)
        after = asyncio.run(database.read_state(self._url))
        database.check_state(after, moment, count)
        return Moment(before=before, searches=searches, reports=reports, after=after), max(peaks)

    def _end_queries_of(self, result: RequestSet) -> None:
        """PostgreSQL goes on with a query after the client that asked for it is gone."""
        if result.cut_after is not None:
            asyncio.run(self._end_queries())

    async def _end_queries(self) -> None:
        async with database.connect(self._url, autocommit=True) as connection:
            await connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND pid <> pg_backend_pid()"
                )
            )

    def roadmap(self, count: int) -> tuple[RoadmapResult, dict[str, dict[str, list[str]]]]:
        """Fictional reviews only: their execution plans can be published."""
        self._new_database()
        content = database.fictional_csv(count, ROADMAP_MONTHS, SEED)
        with Api(self._url, self._folder) as api:
            restaurant = api.create_restaurant()
            imported = api.import_reviews(restaurant, content, count)
            months = api.months(restaurant)
        asyncio.run(database.store_criticisms(self._url, restaurant, SEED))
        moments: dict[Literal["A", "B"], Moment] = {}
        seconds: dict[Literal["A", "B"], dict[str, float]] = {}
        queries: dict[Literal["A", "B"], dict[str, QueryTimes]] = {}
        plans = {}
        year, month = map(int, months[0].split("-"))
        for moment in ("A", "B"):
            moments[moment], _ = self._moment(
                moment, restaurant, count, months[:ROADMAP_REPORTS], ()
            )
            plans[moment] = asyncio.run(
                database.explain_report(self._url, restaurant, Month(year, month))
            )
            seconds[moment] = {name: plan_seconds(lines) for name, lines in plans[moment].items()}
            queries[moment] = {
                name: QueryTimes(
                    done=len(times),
                    median=round(median(times), 4),
                    maximum=round(max(times), 4),
                )
                for name, times in asyncio.run(
                    database.time_queries(self._url, restaurant, count, ROADMAP_REPORTS)
                ).items()
            }
            slowest = max(item.maximum for item in queries[moment].values())
            self._say(f"fictícias, {moment}: consultas diretas, máximo {slowest} s")
            self._say(f"fictícias, {moment}: planos em {sum(seconds[moment].values()):.2f} s")
        result = RoadmapResult(
            size=count,
            months=len(months),
            imported=imported,
            moments=moments,
            query_seconds=seconds,
            repository_queries=queries,
        )
        return result, plans


def plan_seconds(lines: Sequence[str]) -> float:
    """Planning and execution, as the plan itself says."""
    times = [
        float(line.split(":")[1].split()[0])
        for line in lines
        if line.startswith(("Planning Time:", "Execution Time:"))
    ]
    return round(sum(times) / 1000, 4)


def plans_path(run: int) -> Path:
    """Each run has its own file: the plans of the first one explain why it was slow."""
    return Path(__file__).with_name("volume_plans.md" if run == 1 else f"volume_plans_{run}.md")


def render_plans(plans: dict[str, dict[str, list[str]]]) -> str:
    lines = [
        "# Planos de execução do relatório, com avaliações fictícias",
        "",
        f"{ROADMAP_SIZE} avaliações inventadas, em {ROADMAP_MONTHS} meses. Nenhum plano foi "
        "guardado com avaliações reais. A leitura está no [resultado](REPORT.md).",
        "",
    ]
    for moment, queries in plans.items():
        for name, plan in queries.items():
            lines += [f"## Momento {moment}: {name}", "", "```text", *plan, "```", ""]
    return "\n".join(lines)


async def _server_versions(url: URL) -> tuple[str, str, str]:
    async with database.connect(url.set(database="postgres")) as connection:
        server = await connection.scalar(text("SHOW server_version"))
        buffers = await connection.scalar(text("SHOW shared_buffers"))
        vector = await connection.scalar(
            text("SELECT default_version FROM pg_available_extensions WHERE name = 'vector'")
        )
    return str(server), str(buffers), str(vector)


def environment(url: URL) -> Environment:
    """What the times depend on. No name of the machine or of the user."""
    server, buffers, vector = asyncio.run(_server_versions(url))
    memory = {
        name: int(value.split()[0]) / _MIB
        for name, value in (
            line.split(":") for line in Path("/proc/meminfo").read_text().splitlines()
        )
    }
    processor = next(
        line.split(":")[1].strip()
        for line in Path("/proc/cpuinfo").read_text().splitlines()
        if line.startswith("model name")
    )
    return Environment(
        processor=processor,
        cores=os.cpu_count() or 0,
        memory_gib=round(memory["MemTotal"], 1),
        free_memory_gib=round(memory["MemAvailable"], 1),
        load_before=round(os.getloadavg()[0], 2),
        system=platform.freedesktop_os_release().get("PRETTY_NAME", "Linux"),
        kernel=platform.release(),
        python=platform.python_version(),
        postgresql=server,
        pgvector=vector,
        shared_buffers=buffers,
        fastembed=version("fastembed"),
        onnxruntime=version("onnxruntime"),
        mesaiq=version("mesaiq"),
        commit=_git("rev-parse", "--short=12", "HEAD"),
        upload_limit_mib=UPLOAD_LIMIT_MIB,
    )


def _git(*arguments: str) -> str:
    done = subprocess.run(  # noqa: S603
        ["git", *arguments],  # noqa: S607
        cwd=_REPOSITORY,
        capture_output=True,
        check=True,
    )
    return done.stdout.decode().strip()


def read_volume(folder: Path, size: int) -> bytes:
    path = folder / f"volume-{size:05}.csv"
    if not path.is_file():
        raise SourceError(f"falta o arquivo de {size} avaliações")
    return path.read_bytes()


def measure(url: URL, data: Path | None, rehearsal: int, say: Callable[[str], None]) -> None:
    """Real files are measured and stored; a rehearsal is only shown."""
    contents = {size: read_volume(data, size) for size in SIZES} if data else {}
    if data and _git("status", "--porcelain"):
        raise SourceError("há mudanças sem commit: a medição precisa de um commit exato")
    run = Run(date=datetime.now().astimezone().strftime("%d/%m/%Y"), environment=environment(url))
    earlier = Results.load(RESULTS_PATH).runs if data else []
    start = time.perf_counter()

    def keep() -> None:
        if data:  # after every step, so that a failure does not hide what was measured
            Results(runs=[*earlier, run]).save(RESULTS_PATH)

    with tempfile.TemporaryDirectory() as folder:
        steps = Measurement(url, Path(folder), say)
        try:
            if data:
                for size in SIZES:
                    run = run.model_copy(
                        update={"sizes": [*run.sizes, steps.size(contents[size], size)]}
                    )
                    keep()
            else:
                fictional = database.fictional_csv(rehearsal, ROADMAP_MONTHS, SEED)
                run = run.model_copy(update={"sizes": [steps.size(fictional, rehearsal)]})
            roadmap, plans = steps.roadmap(ROADMAP_SIZE if data else rehearsal)
            minutes = round((time.perf_counter() - start) / 60, 1)
            run = run.model_copy(update={"roadmap": roadmap, "minutes": minutes})
            keep()
        finally:
            asyncio.run(database.drop(url))
            say("banco mesaiq_medicao apagado")
    if data:
        plans_path(len(earlier) + 1).write_text(render_plans(plans), encoding="utf-8")
    else:
        print(render(Results(runs=[run])))
    say(f"terminou em {minutes} minutos")


def main() -> int:
    parser = argparse.ArgumentParser(description="Mede buscas e relatórios com muitas avaliações.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--data", type=Path, help="pasta com os arquivos volume-*.csv")
    mode.add_argument("--rehearsal", type=int, nargs="?", const=50, help="avaliações fictícias")
    args = parser.parse_args()
    step = "início"

    def say(message: str) -> None:
        nonlocal step
        step = message
        print(f"[{datetime.now():%H:%M:%S}] {message}", file=sys.stderr, flush=True)

    # The database must be dropped also when the terminal or the system ends the process.
    for ending in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(ending, lambda *_: sys.exit(1))
    try:
        url = database.measurement_url(os.environ.get("MESAIQ_DATABASE_URL"))
        measure(url, args.data and args.data.expanduser(), args.rehearsal or 0, say)
    except SourceError as exc:
        print(f"Erro: {exc}.", file=sys.stderr)
        return 1
    except Exception as exc:  # its message could carry a text or the address
        print(f"Erro {type(exc).__name__}, depois de: {step}.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
