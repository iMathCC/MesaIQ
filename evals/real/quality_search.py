"""Run both searches on the real reviews and write the queue to be labeled blindly.

MESAIQ_DATABASE_URL=postgresql+asyncpg://.../mesaiq_medicao \\
    uv run python -m evals.real.quality_search --data ~/dados/zomato/preparado
    uv run python -m evals.real.quality_search --rehearsal --output <folder>

The rules are in evals/real/README.md. Prints only counts, and nothing about which search
found more: who runs this also labels.
"""

import argparse
import asyncio
import csv
import io
import logging
import os
import random
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from evals.real import volume_database as database
from evals.real.prepare import HEADER
from evals.real.quality_files import (
    ANSWERS,
    FOLDER,
    ORIGIN,
    QUEUE,
    RESTAURANTS,
    Found,
    Origin,
    Question,
    Queue,
    QueueItem,
    open_folder,
    read_private,
    read_questions,
    run_quietly,
    write_private,
)
from evals.real.source import SourceError
from evals.search.pool import text_search
from evals.search.records import METHODS, REVIEWS_PATH, TOP, Method, SearchReview
from mesaiq.application.dtos.import_reviews import RowErrorDetail
from mesaiq.application.ports.embedding_provider import EmbeddingProvider
from mesaiq.application.use_cases.generate_embeddings import GenerateEmbeddingsUseCase
from mesaiq.application.use_cases.import_reviews import ImportReviewsUseCase, parse_review
from mesaiq.application.use_cases.search_reviews import SearchReviewsUseCase
from mesaiq.domain.entities.restaurant import Restaurant
from mesaiq.infrastructure.ai.local_embedding_adapter import LocalEmbeddingAdapter
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from mesaiq.infrastructure.parsers.csv_review_parser import CsvReviewParserImpl

SEED = "mesaiq-1.3-qualidade"
REPEATED = 20
VECTORS_PER_CALL = 500
_REPOSITORY = Path(__file__).resolve().parents[2]

# (position of the question, search) -> codes of the reviews, best first.
type Rankings = Mapping[tuple[int, Method], Sequence[str]]
type Sessions = async_sessionmaker[AsyncSession]


# --- Queue ----------------------------------------------------------------------------------


def build_queue(
    questions: Sequence[Question], texts: Mapping[str, str], rankings: Rankings
) -> tuple[list[QueueItem], list[Found], dict[int, int]]:
    """One queue with the questions mixed, and some items of its first half again in the end."""
    chooser = random.Random(SEED)  # noqa: S311 - reproducibility, not security
    # Sorted first, so that the order depends only on the seed, and not on the searches.
    pairs = sorted({(q, code) for (q, _), codes in rankings.items() for code in codes})
    chooser.shuffle(pairs)
    shown = pairs[: len(pairs) // 2]
    again = chooser.sample(range(len(shown)), min(REPEATED, len(shown)))
    items = [
        QueueItem(id=number, question=questions[q].text, text=texts[code])
        for number, (q, code) in enumerate([*pairs, *(pairs[i] for i in again)], start=1)
    ]
    item_of = {pair: number for number, pair in enumerate(pairs, start=1)}
    found = [
        Found(question=q, method=method, rank=rank, item=item_of[q, code])
        for (q, method), codes in sorted(rankings.items())
        for rank, code in enumerate(codes, start=1)
    ]
    repeats = {len(pairs) + n: i + 1 for n, i in enumerate(again, start=1)}
    return items, found, repeats


# --- Searches -------------------------------------------------------------------------------


async def search_all(
    sessions: Sessions,
    provider: EmbeddingProvider,
    files: Sequence[bytes],
    questions: Sequence[Question],
    say: Callable[[str], None],
    created: list[UUID] | None = None,
) -> Rankings:
    """Import each file as a restaurant, generate the vectors and run the questions."""

    def uow() -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(sessions)

    restaurants: list[UUID] = []
    imported = generated = 0
    for number, content in enumerate(files, start=1):
        restaurant = Restaurant(name=f"Restaurante {number:02}")
        async with uow() as unit:
            await unit.restaurants.create(restaurant)
            await unit.commit()
        restaurants.append(restaurant.id)
        if created is not None:
            created.append(restaurant.id)
        result = await ImportReviewsUseCase(uow, CsvReviewParserImpl()).execute(
            restaurant_id=restaurant.id, filename="avaliacoes.csv", content=content
        )
        if not result.rows_total or result.rows_imported != result.rows_total:
            raise SourceError("a importação não gravou todas as avaliações")
        imported += result.rows_imported
    say(f"{imported} avaliações importadas ao todo")

    generate = GenerateEmbeddingsUseCase(uow, provider)
    for restaurant_id in restaurants:
        pending = 1
        while pending:
            step = await generate.execute(restaurant_id=restaurant_id, limit=VECTORS_PER_CALL)
            pending = step.pending
            generated += step.generated
            if pending and not step.generated:
                raise SourceError("uma chamada não gerou nenhum vetor")
    say(f"{generated} vetores gerados")

    search = SearchReviewsUseCase(uow, provider)
    rankings: dict[tuple[int, Method], list[str]] = {}
    for position, question in enumerate(questions):
        restaurant_id = restaurants[question.restaurant - 1]
        hits = await search.execute(restaurant_id=restaurant_id, question=question.text, limit=TOP)
        if len(hits.hits) != TOP or hits.pending:
            raise SourceError("uma busca não veio completa")
        rankings[position, "semantic"] = [hit.review.external_id for hit in hits.hits]
        async with sessions() as session:
            words = await text_search(session, restaurant_id, question.text)
        rankings[position, "text"] = [code for code, _ in words]
    say(f"{len(questions)} perguntas feitas nas {len(METHODS)} buscas")
    return rankings


async def _search_in_new_database(
    url: URL,
    folder: Path,
    files: Sequence[bytes],
    questions: Sequence[Question],
    say: Callable[[str], None],
) -> Rankings:
    await database.drop(url)
    await database.create(url)
    await asyncio.to_thread(database.migrate, url, folder)
    engine = create_async_engine(url)
    provider = LocalEmbeddingAdapter()
    try:
        sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
        return await search_all(sessions, provider, files, questions, say)
    finally:
        provider.close()
        await engine.dispose()


# --- Files ----------------------------------------------------------------------------------


def commit_without_changes(repository: Path = _REPOSITORY) -> str:
    """The questions and the rules must be the ones of an exact commit."""

    def git(*arguments: str) -> str:
        done = subprocess.run(  # noqa: S603
            ["git", *arguments],  # noqa: S607
            cwd=repository,
            capture_output=True,
            check=True,
        )
        return done.stdout.decode().strip()

    if git("status", "--porcelain"):
        raise SourceError("há mudanças sem commit: as perguntas e as regras precisam estar no Git")
    return git("rev-parse", "--short=12", "HEAD")


def refuse_labeled(folder: Path, *, fictional: bool) -> None:
    if (folder / ANSWERS).exists():
        raise SourceError("a pasta já tem respostas, e nada foi trocado")
    if (folder / QUEUE).exists() and (
        read_private(folder / QUEUE, Queue).fictional is not fictional
    ):
        raise SourceError("a pasta tem itens de outro tipo, reais ou de ensaio")


def read_files(folder: Path) -> list[bytes]:
    paths = [folder / f"qualidade-{number:02}.csv" for number in range(1, RESTAURANTS + 1)]
    if missing := [path.name for path in paths if not path.is_file()]:
        raise SourceError(f"faltam arquivos: {', '.join(missing)}")
    return [path.read_bytes() for path in paths]


def fictional_files() -> list[bytes]:
    """The invented reviews of evals/search, as three restaurants."""
    reviews = SearchReview.load(REVIEWS_PATH)
    first = [review for review in reviews if review.restaurant == reviews[0].restaurant]
    second = [review for review in reviews if review.restaurant != reviews[0].restaurant]
    files = []
    for number, group in enumerate((first, second, reviews[::2]), start=1):
        file = io.StringIO(newline="")
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(HEADER)
        for r in group:
            code = f"{number}-{r.id}"
            writer.writerow(("ficticio", code, r.rating, r.content, "2026-01-01", "", ""))
        files.append(file.getvalue().encode())
    return files


def texts_by_code(files: Sequence[bytes]) -> dict[str, str]:
    """The texts as MesaIQ stores them."""
    texts: dict[str, str] = {}
    for content in files:
        for row in CsvReviewParserImpl().parse(content):
            review = parse_review(row, UUID(int=0))
            if isinstance(review, RowErrorDetail):
                raise SourceError("o MesaIQ não aceita uma das avaliações")
            if review.external_id in texts:
                raise SourceError("uma avaliação aparece em dois lugares")
            texts[review.external_id] = review.content
    return texts


def search(url: URL, data: Path | None, output: Path, say: Callable[[str], None]) -> None:
    commit = commit_without_changes()
    questions = read_questions()
    output = open_folder(output)
    refuse_labeled(output, fictional=data is None)
    files = read_files(data.expanduser()) if data else fictional_files()
    texts = texts_by_code(files)

    async def run(folder: Path) -> Rankings:
        try:
            return await _search_in_new_database(url, folder, files, questions, say)
        finally:
            await database.drop(url)
            say(f"banco {database.DATABASE} apagado")

    with tempfile.TemporaryDirectory() as folder:
        rankings = asyncio.run(run(Path(folder)))

    items, found, repeats = build_queue(questions, texts, rankings)
    origin = Origin(
        fictional=data is None,
        date=datetime.now().astimezone().strftime("%d/%m/%Y"),
        commit=commit,
        reviews=len(texts),
        found=found,
        repeats=repeats,
        fingerprints={item.id: item.fingerprint() for item in items},
    )
    refuse_labeled(output, fictional=data is None)  # it may have been labeled meanwhile
    write_private(output / ORIGIN, origin)
    write_private(output / QUEUE, Queue(fictional=data is None, items=items))
    say(f"{len(items)} itens para rotular, com {len(repeats)} repetidos no fim")


def main() -> int:
    parser = argparse.ArgumentParser(description="Faz as buscas e prepara a fila de rotulagem.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--data", type=Path, help="pasta com os arquivos qualidade-*.csv")
    mode.add_argument("--rehearsal", action="store_true", help="usa avaliações fictícias")
    parser.add_argument("--output", type=Path, help=f"o padrão é {FOLDER}")
    args = parser.parse_args()
    if args.rehearsal and not args.output:
        parser.error("o ensaio precisa de --output, para não usar a pasta das avaliações reais")

    def say(message: str) -> None:
        print(f"[{datetime.now():%H:%M:%S}] {message}", flush=True)

    os.umask(0o077)
    logging.disable(logging.CRITICAL)  # a log line could carry a text
    # The database must be dropped also when the terminal or the system ends the process.
    for ending in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(ending, lambda *_: sys.exit(1))
    return run_quietly(
        lambda: search(
            database.measurement_url(os.environ.get("MESAIQ_DATABASE_URL")),
            args.data,
            args.output or FOLDER,
            say,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
