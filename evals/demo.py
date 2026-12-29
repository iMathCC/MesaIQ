"""Prepare the database of the MCP demonstration, only with the fictional data of the project.

    uv run python -m evals.demo --database mesaiq_demo

Creates the database if needed, runs the migrations and stores the reviews, the fixed
analyses and the vectors. Uses the server and user of MESAIQ_DATABASE_URL, but never its
database. Calls no language model. Can run again: complete data is left as it is.
"""

import argparse
import asyncio
import os
import subprocess
import sys
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import ValidationError
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from evals.answers.dataset import load_reviews, store_dataset
from evals.answers.records import ANALYSES_PATH, FixedAnalysis
from mesaiq.application.dtos.analysis import AnalysisConfig
from mesaiq.application.ports.embedding_provider import EmbeddingProvider
from mesaiq.config import CommonSettings, get_settings
from mesaiq.infrastructure.ai.local_embedding_adapter import LocalEmbeddingAdapter
from mesaiq.infrastructure.database.models import (
    Restaurant,
    Review,
    ReviewAnalysis,
    ReviewEmbedding,
)
from mesaiq.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork

DEMO_DATABASE = "mesaiq_demo"
RESTAURANTS = ("cantina", "sertao", "quintal")
# Fixed, so that the registration in the client still works after preparing it again.
RESTAURANT_IDS = {name: uuid5(NAMESPACE_URL, f"mesaiq-demo:{name}") for name in RESTAURANTS}

# Shown to people. The name used by the collection of the answers stays as it is.
DISPLAY_NAMES = {
    "cantina": "Cantina (fictícia)",
    "sertao": "Sertão (fictício)",
    "quintal": "Quintal (fictício)",
}


class DemoRefusedError(Exception):
    """The database is not the one of the demonstration."""


def demo_url(base_url: str, database: str) -> URL:
    """Same server and user, always on ``mesaiq_demo``."""
    if database != DEMO_DATABASE:
        raise DemoRefusedError(f"a demonstração só pode usar o banco {DEMO_DATABASE}")
    return make_url(base_url).set(database=database)


def demo_config() -> AnalysisConfig:
    """The default configuration, which the MCP server uses when nothing else is said."""
    fields = CommonSettings.model_fields
    return AnalysisConfig(
        provider_name=fields["analysis_provider_name"].default,
        model_name=fields["analysis_model_name"].default,
        prompt_version=fields["analysis_prompt_version"].default,
    )


async def create_database(url: URL) -> bool:
    """Create the database if it does not exist, from the maintenance database."""
    engine = create_async_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            found = await connection.scalar(
                text("SELECT EXISTS (SELECT FROM pg_database WHERE datname = :name)"),
                {"name": DEMO_DATABASE},
            )
            if not found:
                await connection.exec_driver_sql(f'CREATE DATABASE "{DEMO_DATABASE}"')
            return not found
    finally:
        await engine.dispose()


def migrate(url: URL) -> None:
    """Run Alembic in another process, which gets the address by the environment."""
    environment = os.environ | {"MESAIQ_DATABASE_URL": url.render_as_string(hide_password=False)}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], env=environment, check=True
    )


async def _counts(session: AsyncSession) -> tuple[int, int, int]:
    """Reviews, analyses and vectors of the three restaurants."""
    mine = Review.restaurant_id.in_(RESTAURANT_IDS.values())
    reviews = select(func.count()).select_from(Review).where(mine)
    analyses = select(func.count(ReviewAnalysis.id)).join(Review).where(mine)
    vectors = select(func.count(ReviewEmbedding.review_id)).join(Review).where(mine)
    return (
        (await session.execute(reviews)).scalar_one(),
        (await session.execute(analyses)).scalar_one(),
        (await session.execute(vectors)).scalar_one(),
    )


async def _set_display_names(sessions: async_sessionmaker[AsyncSession]) -> None:
    """Also corrects a database prepared before these names existed."""
    async with sessions() as session:
        for key, name in DISPLAY_NAMES.items():
            mine = Restaurant.id == RESTAURANT_IDS[key]
            await session.execute(update(Restaurant).where(mine).values(name=name))
        await session.commit()


async def fill(
    sessions: async_sessionmaker[AsyncSession], embeddings: EmbeddingProvider
) -> tuple[bool, tuple[int, int, int]]:
    """Store the data unless it is complete. An interrupted preparation starts again."""
    total = len(load_reviews())
    expected = (total, len(FixedAnalysis.load(ANALYSES_PATH)), total)
    async with sessions() as session:
        found = await _counts(session)
    if found == expected:
        await _set_display_names(sessions)
        return False, found
    async with sessions() as session:
        await session.execute(delete(Restaurant).where(Restaurant.id.in_(RESTAURANT_IDS.values())))
        await session.commit()
    created: dict[str, UUID] = {}
    await store_dataset(
        lambda: SqlAlchemyUnitOfWork(sessions),
        sessions,
        embeddings,
        demo_config(),
        created,
        RESTAURANT_IDS,
    )
    await _set_display_names(sessions)
    async with sessions() as session:
        found = await _counts(session)
    if found != expected:
        raise RuntimeError("the stored data is incomplete")
    return True, found


async def _fill_demo(url: URL) -> tuple[bool, tuple[int, int, int]]:
    engine = create_async_engine(url)
    embeddings = LocalEmbeddingAdapter()
    try:
        return await fill(async_sessionmaker(bind=engine, expire_on_commit=False), embeddings)
    finally:
        embeddings.close()
        await engine.dispose()


def main() -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description="Prepara o banco da demonstração do MCP.")
    parser.add_argument("--database", required=True, help=f"só aceita {DEMO_DATABASE}")
    args = parser.parse_args()
    try:
        url = demo_url(get_settings().database_url.get_secret_value(), args.database)
        is_new = asyncio.run(create_database(url))
        print("Banco criado." if is_new else "O banco já existia.")
        migrate(url)
        stored, (reviews, analyses, vectors) = asyncio.run(_fill_demo(url))
    except DemoRefusedError as exc:
        print(f"Recusado: {exc}.", file=sys.stderr)
        return 1
    except ValidationError:
        print("Falta MESAIQ_DATABASE_URL.", file=sys.stderr)
        return 1
    except Exception as exc:  # its message may quote the address
        print(f"A preparação falhou ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print("Dados gravados." if stored else "Os dados já estavam completos.")
    print(f"{reviews} avaliações, {analyses} análises fixas e {vectors} vetores. Restaurantes:")
    for name, restaurant_id in RESTAURANT_IDS.items():
        print(f"  {name}: {restaurant_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
