"""How to run the queries that join reviews and analyses."""

from sqlalchemy import Result, Select, text
from sqlalchemy.ext.asyncio import AsyncSession


async def execute_with_analyses[*Columns](
    session: AsyncSession, statement: Select[*Columns]
) -> Result[*Columns]:
    """Run a query that joins reviews and analyses. Every one of them must come through here."""
    # Until PostgreSQL has statistics of the tables, it expects one analysis and compares every
    # review with every analysis. LOCAL ends with the transaction. See evals/real/volume_notes.md.
    await session.execute(text("SET LOCAL enable_nestloop = off"))
    return await session.execute(statement)
