"""The disposable database of the volume measurement.

It holds real texts, so it is always ``mesaiq_medicao`` and is dropped in the end. No other
database can be reached from here.
"""

import csv
import io
import os
import random
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

from sqlalchemy import Executable, Select, insert, select, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import NullPool
from sqlalchemy.sql.expression import ClauseElement

from evals.real.source import SourceError
from evals.real.volume_results import StatisticsState
from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.dtos.answers import Period
from mesaiq.application.dtos.embeddings import EmbeddingModel
from mesaiq.application.dtos.priorities import MonthCount
from mesaiq.application.use_cases.list_reviews import DEFAULT_PAGE_SIZE
from mesaiq.domain.enums import AnalysisStatus, AspectCategory, Sentiment
from mesaiq.domain.month import Month
from mesaiq.infrastructure.database.models import Review, ReviewAnalysis, ReviewAspect
from mesaiq.infrastructure.database.repositories.priority_repository import (
    SqlAlchemyPriorityRepository,
)
from mesaiq.infrastructure.database.repositories.review_repository import (
    SqlAlchemyReviewRepository,
)
from mesaiq.infrastructure.database.repositories.statistics_repository import (
    SqlAlchemyStatisticsRepository,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

DATABASE = "mesaiq_medicao"
CONFIG = AnalysisConfig(provider_name="inventado", model_name="inventado", prompt_version="v0")
CRITICIZED_SHARE = 0.4
FICTIONAL_SOURCE = "ficticio"
_REPOSITORY = Path(__file__).resolve().parents[2]
_INSERT_CHUNK = 5_000


def measurement_url(address: str | None) -> URL:
    """The address given, only if it is of the disposable database. Never quotes it."""
    try:
        url = make_url(address or "")
    except Exception:
        raise SourceError("MESAIQ_DATABASE_URL falta ou não é um endereço válido") from None
    if url.database != DATABASE or url.drivername != "postgresql+asyncpg":
        raise SourceError(f"a medição só pode usar o banco {DATABASE}, com postgresql+asyncpg")
    return url


@asynccontextmanager
async def connect(url: URL, *, autocommit: bool = False) -> "AsyncIterator[AsyncConnection]":
    options: dict[str, Any] = {"isolation_level": "AUTOCOMMIT"} if autocommit else {}
    engine = create_async_engine(url, poolclass=NullPool, **options)
    try:
        async with engine.connect() as connection:
            yield connection
            if not autocommit:
                await connection.commit()
    finally:
        await engine.dispose()


async def drop(url: URL) -> None:
    """Also ends the queries that a stopped set left running."""
    async with connect(url.set(database="postgres"), autocommit=True) as connection:
        await connection.exec_driver_sql(f'DROP DATABASE IF EXISTS "{DATABASE}" WITH (FORCE)')


async def create(url: URL) -> None:
    async with connect(url.set(database="postgres"), autocommit=True) as connection:
        await connection.exec_driver_sql(f'CREATE DATABASE "{DATABASE}"')


def migrate(url: URL, folder: Path) -> None:
    """Run Alembic from an empty folder, where there is no ``.env`` to read."""
    done = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(_REPOSITORY / "alembic.ini"),
            "upgrade",
            "head",
        ],
        env=clean_environment(url),
        cwd=folder,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if done.returncode:
        raise SourceError("as migrations falharam")


def clean_environment(url: URL) -> dict[str, str]:
    """The environment without any setting of MesaIQ, and so without the key of Gemini."""
    kept = {name: value for name, value in os.environ.items() if not name.startswith("MESAIQ_")}
    return kept | {"MESAIQ_DATABASE_URL": url.render_as_string(hide_password=False)}


async def disable_autovacuum(url: URL) -> None:
    """Only in the tables of this database: the server and the others stay as they are."""
    async with connect(url) as connection:
        for table in await _tables(connection):
            await connection.exec_driver_sql(
                f'ALTER TABLE "{table}" SET '
                "(autovacuum_enabled = false, toast.autovacuum_enabled = false)"
            )


async def _tables(connection: AsyncConnection) -> list[str]:
    query = "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1"
    return list((await connection.execute(text(query))).scalars())


async def read_state(url: URL) -> StatisticsState:
    query = """
        SELECT
            count(*) AS tables,
            count(*) FILTER (
                WHERE 'autovacuum_enabled=false' = ANY (c.reloptions)
            ) AS without_autovacuum,
            coalesce(sum(s.analyze_count + s.autoanalyze_count), 0)::int AS analyze_runs,
            (SELECT count(*) FROM pg_stats WHERE schemaname = 'public') AS columns,
            max(c.reltuples) FILTER (WHERE c.relname = 'reviews')::int AS estimated
        FROM pg_class c
        JOIN pg_stat_user_tables s ON s.relid = c.oid
        WHERE s.schemaname = 'public'
    """
    async with connect(url) as connection:
        row = (await connection.execute(text(query))).one()
    return StatisticsState(
        tables=row.tables,
        tables_without_autovacuum=row.without_autovacuum,
        analyze_runs=row.analyze_runs,
        columns_with_statistics=row.columns,
        estimated_reviews=row.estimated,
    )


def check_state(state: StatisticsState, moment: str, reviews: int) -> None:
    """Stop instead of publishing a time under the wrong moment."""
    if state.tables_without_autovacuum != state.tables:
        raise SourceError("o autovacuum não está desligado em todas as tabelas")
    without = state.columns_with_statistics == state.analyze_runs == 0
    if moment == "A" and not (without and state.estimated_reviews == -1):
        raise SourceError("o momento A já tinha estatísticas")
    if moment == "B" and (without or state.estimated_reviews != reviews):
        raise SourceError("o momento B não tinha estatísticas atualizadas")


async def analyze(url: URL) -> None:
    async with connect(url, autocommit=True) as connection:
        await connection.exec_driver_sql("ANALYZE")


# --- Invented data --------------------------------------------------------------------------


def invented_criticisms(count: int, seed: str) -> dict[int, list[AspectCategory]]:
    """Which reviews get one or two negative aspects. The texts are never looked at."""
    chooser = random.Random(seed)  # noqa: S311
    chosen = sorted(chooser.sample(range(count), round(count * CRITICIZED_SHARE)))
    return {
        position: chooser.sample(list(AspectCategory), chooser.choice((1, 2)))
        for position in chosen
    }


async def store_criticisms(url: URL, restaurant_id: UUID, seed: str) -> tuple[int, int]:
    """Mark every review as analyzed. Return how many have criticism, and the criticisms."""
    async with connect(url) as connection:
        ids = list(
            (
                await connection.execute(
                    select(Review.id)
                    .where(Review.restaurant_id == restaurant_id)
                    .order_by(Review.external_id)
                )
            ).scalars()
        )
        chosen = invented_criticisms(len(ids), seed)
        now = datetime.now(UTC)
        analyses = [
            {
                "id": uuid4(),
                "review_id": review_id,
                "provider_name": CONFIG.provider_name,
                "model_name": CONFIG.model_name,
                "prompt_version": CONFIG.prompt_version,
                "status": AnalysisStatus.COMPLETED.value,
                "overall_sentiment": Sentiment.NEUTRAL.value,
                "summary": "Resumo inventado, só para medir o tempo.",
                "attempt_count": 1,
                "finished_at": now,
            }
            for review_id in ids
        ]
        aspects = [
            {
                "id": uuid4(),
                "analysis_id": analyses[position]["id"],
                "category": category.value,
                "sentiment": Sentiment.NEGATIVE.value,
                "evidence": "Trecho inventado, só para medir o tempo.",
            }
            for position, categories in chosen.items()
            for category in categories
        ]
        for model, rows in ((ReviewAnalysis, analyses), (ReviewAspect, aspects)):
            for start in range(0, len(rows), _INSERT_CHUNK):
                await connection.execute(insert(model), rows[start : start + _INSERT_CHUNK])
    return len(chosen), len(aspects)


_WORDS = (
    "comida atendimento prato mesa conta garçom sobremesa pizza peixe arroz salada bebida "
    "chegou estava muito pouco bom ruim frio quente rápido lento caro barato gostei voltaria "
    "domingo almoço jantar família amigos pedido entrega caixa molho tempero espera fila"
).split()


def fictional_csv(count: int, months: int, seed: str) -> bytes:
    """Random words, with about the lengths of the real texts (median 271, p95 954)."""
    chooser = random.Random(seed)  # noqa: S311
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(("source_system", "external_id", "rating", "content", "reviewed_at"))
    first = datetime(2026, 1, 1, 12, tzinfo=UTC)
    days = (Month(2026, months).start - Month(2026, 1).start).days + 28
    for number in range(count):
        length = min(max(int(chooser.lognormvariate(5.602, 0.765)), 10), 19_000)
        words = " ".join(chooser.choices(_WORDS, k=length // 5))
        day = first + timedelta(days=chooser.randrange(days))
        writer.writerow(
            (FICTIONAL_SOURCE, f"f{number:06}", chooser.randint(1, 5), words, day.isoformat())
        )
    return out.getvalue().encode()


# --- Execution plans, of fictional data only ------------------------------------------------


class _Explain(Executable, ClauseElement):
    inherit_cache = False

    def __init__(self, statement: ClauseElement) -> None:
        self.statement = statement


@compiles(_Explain)
def _explain(element: _Explain, compiler: Any, **options: Any) -> str:
    return "EXPLAIN (ANALYZE, BUFFERS) " + str(compiler.process(element.statement, **options))


class _Recorder:
    """Stands for the session of a repository, to get its queries instead of running them."""

    def __init__(self) -> None:
        self.statements: list[ClauseElement] = []
        self.settings: list[Executable] = []  # what the repository adjusts before its queries

    async def execute(self, statement: Executable) -> Sequence[Any]:
        if isinstance(statement, Select):
            self.statements.append(statement)
        else:
            self.settings.append(statement)
        return []


async def report_queries(
    restaurant_id: UUID, month: Month, analyzed: int, recorder: _Recorder | None = None
) -> Iterator[Any]:
    """The queries of GetPrioritiesUseCase, taken from the repository that it uses."""
    recorder = recorder or _Recorder()
    repository = SqlAlchemyPriorityRepository(cast(AsyncSession, recorder))
    names = ["Contagem por mês", "Críticas do mês", "Críticas do mês anterior", "Avaliações do mês"]
    await repository.months(restaurant_id=restaurant_id, config=CONFIG)
    for wanted in (month, month.previous):
        if wanted is None:
            raise SourceError("o mês do plano precisa ter um anterior")
        await repository.criticisms(
            restaurant_id=restaurant_id,
            config=CONFIG,
            count=MonthCount(wanted, analyzed, analyzed),
        )
    await repository.evidence(restaurant_id=restaurant_id, config=CONFIG, month=month, limit=3)
    return iter(zip(names, recorder.statements, strict=True))


async def explain_report(url: URL, restaurant_id: UUID, month: Month) -> dict[str, list[str]]:
    """The plan of each query, refused if there is any review that is not fictional."""
    async with connect(url) as connection:
        others = await connection.scalar(
            text("SELECT count(*) FROM reviews WHERE source_system <> :fictional"),
            {"fictional": FICTIONAL_SOURCE},
        )
        if others:
            raise SourceError("o plano só pode ser guardado com avaliações fictícias")
        plans = {}
        recorder = _Recorder()
        queries = await report_queries(restaurant_id, month, 1000, recorder)
        for setting in recorder.settings:  # they last until the end of this transaction
            await connection.execute(setting)
        for name, statement in queries:
            plans[name] = list((await connection.execute(_Explain(statement))).scalars())
    return plans


# --- Queries straight from the repositories ----------------------------------------------------


async def _last_page(session: AsyncSession, restaurant_id: UUID, reviews: int) -> None:
    await SqlAlchemyReviewRepository(session).list_with_analysis(
        restaurant_id=restaurant_id,
        config=CONFIG,
        limit=DEFAULT_PAGE_SIZE,
        offset=max(reviews - DEFAULT_PAGE_SIZE, 0),
    )


# Called with the session, the restaurant and how many reviews it has. The queue of analyses is
# left out because it writes.
_QUERIES: dict[str, Callable[[AsyncSession, UUID, int], Awaitable[object]]] = {
    "Métricas (review_statistics)": lambda session, restaurant_id, _: (
        SqlAlchemyStatisticsRepository(session).review_statistics(
            restaurant_id=restaurant_id, config=CONFIG, period=Period()
        )
    ),
    "Críticas (top_issues)": lambda session, restaurant_id, _: SqlAlchemyStatisticsRepository(
        session
    ).top_issues(restaurant_id=restaurant_id, config=CONFIG, period=Period(), limit=5),
    "Cobertura (coverage)": lambda session, restaurant_id, _: SqlAlchemyStatisticsRepository(
        session
    ).coverage(restaurant_id=restaurant_id, config=CONFIG, model=EmbeddingModel("inventado", "v0")),
    "Última página (list_with_analysis)": _last_page,
}


async def time_queries(
    url: URL, restaurant_id: UUID, reviews: int, times: int
) -> dict[str, list[float]]:
    """Seconds of each call. Each one has its own transaction, as in the product."""
    found: dict[str, list[float]] = {name: [] for name in _QUERIES}
    for name, call in _QUERIES.items():
        for _ in range(times):
            async with connect(url) as connection, AsyncSession(connection) as session:
                start = time.perf_counter()
                await call(session, restaurant_id, reviews)
                found[name].append(time.perf_counter() - start)
    return found
