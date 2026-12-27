"""The two barriers that keep the MCP server from writing: the transaction and the user."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

APPLICATION_NAME = "mesaiq-mcp"
CONNECT_TIMEOUT_SECONDS = 5
STATEMENT_TIMEOUT_MS = 10_000

# All that the four tools read. import_jobs and alembic_version stay out.
READABLE_TABLES = (
    "restaurants",
    "reviews",
    "review_analyses",
    "review_aspects",
    "review_embeddings",
)

# Privileges come from the database itself, so they include those granted to PUBLIC and
# those inherited from other roles. Membership is refused as a whole: SET ROLE would use it.
_USER_CHECK = text(
    """
    WITH relations AS (
        SELECT c.oid, c.relkind, c.relowner
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'
    )
    SELECT
        r.rolsuper AS superuser,
        r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls AS attributes,
        EXISTS (SELECT FROM pg_auth_members m WHERE m.member = r.oid) AS member,
        EXISTS (SELECT FROM relations WHERE relowner = r.oid)
            OR EXISTS (SELECT FROM pg_namespace WHERE nspowner = r.oid)
            OR EXISTS (
                SELECT FROM pg_database WHERE datname = current_database() AND datdba = r.oid
            ) AS owner,
        EXISTS (
            SELECT FROM relations
            WHERE relkind IN ('r', 'p', 'v', 'm', 'f') AND (
                has_table_privilege(
                    r.oid, oid, 'INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER'
                ) OR has_any_column_privilege(r.oid, oid, 'INSERT, UPDATE, REFERENCES')
            )
        ) OR EXISTS (
            SELECT FROM relations
            -- CASE fixes the order: the function fails when it gets something else.
            WHERE CASE WHEN relkind = 'S'
                THEN has_sequence_privilege(r.oid, oid, 'USAGE, UPDATE') ELSE false END
        ) AS writes,
        has_database_privilege(r.oid, current_database(), 'CREATE') OR EXISTS (
            SELECT FROM pg_namespace
            WHERE nspname NOT LIKE 'pg\\_%' AND nspname <> 'information_schema'
                AND has_schema_privilege(r.oid, oid, 'CREATE')
        ) AS creates,
        (
            SELECT bool_and(COALESCE(
                has_table_privilege(r.oid, to_regclass('public.' || name), 'SELECT'), false
            ))
            FROM unnest(CAST(:tables AS text[])) AS name
        ) AS reads
    FROM pg_roles r WHERE r.rolname = session_user
    """
)
_PROBLEMS = {
    "superuser": "é superusuário",
    "attributes": "pode criar usuários ou bancos, replicar ou ignorar regras de acesso",
    "member": "faz parte de outro papel do PostgreSQL",
    "owner": "é dono do banco, de um schema ou de tabelas",
    "writes": "tem permissão de escrita",
    "creates": "pode criar objetos no banco",
}


class UnsafeDatabaseUserError(Exception):
    """The user could write, or cannot read what the tools need. The message is safe."""


def create_read_only_engine(url: str) -> AsyncEngine:
    """Open every transaction as READ ONLY, whatever the user is allowed to do."""
    return create_async_engine(
        url,
        pool_pre_ping=True,
        execution_options={"postgresql_readonly": True},
        # Errors would otherwise carry the parameters of the query.
        hide_parameters=True,
        connect_args={
            "timeout": CONNECT_TIMEOUT_SECONDS,
            "server_settings": {
                "application_name": APPLICATION_NAME,
                "statement_timeout": str(STATEMENT_TIMEOUT_MS),
            },
        },
    )


async def ensure_read_only_user(engine: AsyncEngine) -> None:
    """Ask the database what the connected user may do.

    Raises:
        UnsafeDatabaseUserError: the user has more than SELECT, or less than needed.
    """
    async with engine.connect() as connection:
        row = (await connection.execute(_USER_CHECK, {"tables": list(READABLE_TABLES)})).one()
    found = row._mapping
    problems = [message for name, message in _PROBLEMS.items() if found[name]]
    if problems:
        raise UnsafeDatabaseUserError("o usuário do banco " + "; ".join(problems))
    if not found["reads"]:
        raise UnsafeDatabaseUserError(
            "o usuário do banco não pode ler todas as tabelas necessárias, ou elas não existem"
        )
