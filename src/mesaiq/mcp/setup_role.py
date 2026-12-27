"""Command ``mesaiq-mcp-role``: prepare the read-only PostgreSQL user of the MCP server."""

import argparse
import asyncio
import sys
from pathlib import Path

from pydantic import ValidationError

from mesaiq.config import get_settings
from mesaiq.infrastructure.database.read_only import UnsafeDatabaseUserError
from mesaiq.infrastructure.database.read_only_role import RoleSetupError, setup_read_only_role


def default_env_file(database: str) -> Path:
    """Outside the repository."""
    return Path.home() / ".config" / "mesaiq" / f"{database}.env"


def main() -> int:
    """Command-line entry point. The password is generated and never shown."""
    parser = argparse.ArgumentParser(
        prog="mesaiq-mcp-role",
        description="Cria o usuário só de leitura do servidor MCP e guarda a conexão em um "
        "arquivo fechado aos outros usuários. Usa a conexão de MESAIQ_DATABASE_URL, que "
        "precisa poder criar usuários. Pode ser repetido.",
    )
    parser.add_argument("--database", required=True, help="banco que o servidor MCP vai ler")
    parser.add_argument(
        "--env-file", type=Path, help="padrão: ~/.config/mesaiq/<banco>.env, fora do repositório"
    )
    args = parser.parse_args()
    env_file = args.env_file or default_env_file(args.database)
    try:
        admin_url = get_settings().database_url.get_secret_value()
        role = asyncio.run(setup_read_only_role(admin_url, args.database, env_file))
    except (RoleSetupError, UnsafeDatabaseUserError) as exc:
        print(f"Usuário não configurado: {exc}.", file=sys.stderr)
        return 1
    except ValidationError:
        print("Usuário não configurado: falta MESAIQ_DATABASE_URL.", file=sys.stderr)
        return 1
    except Exception as exc:  # its message may quote the SQL or the address
        print(f"Usuário não configurado ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print(f"Usuário {role} pronto, só com SELECT. Conexão guardada em {env_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
