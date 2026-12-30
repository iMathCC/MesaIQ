"""Keep real reviews out of Git. Run before a commit; a test also runs it.

uv run python -m evals.real.guard

Looks at every file that Git tracks or would add. Names the files, never their content.
"""

import re
import subprocess
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from evals.real import quality_files
from evals.real.prepare import RESTAURANT_PREFIX, REVIEW_PREFIX
from evals.real.volume_results import RESULTS_PATH, Results

# The repository has no data in these formats, so any of them is a mistake.
_DATA_SUFFIXES = {".csv", ".tsv", ".xlsx", ".parquet", ".zip", ".gz", ".7z", ".key", ".tmp"}
_REAL_FOLDER = Path("evals/real")
_REAL_FOLDER_SUFFIXES = {".py", ".md"}
# The models of these files have no field for a free text, and refuse the ones they do not know.
_NUMBERS: dict[Path, Callable[[Path], object]] = {
    _REAL_FOLDER / RESULTS_PATH.name: Results.load,
    _REAL_FOLDER / quality_files.RESULTS_PATH.name: lambda path: (
        quality_files.Results.model_validate_json(path.read_bytes())
    ),
}
# Every prepared row has these codes, so a row pasted into any other file is found too.
_CODE = re.compile(rf"(?:{REVIEW_PREFIX}|{RESTAURANT_PREFIX})[0-9a-f]{{32}}".encode())


def leaks(root: Path) -> list[str]:
    """Paths that look like real data, with the reason."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],  # noqa: S607
        cwd=root,
        capture_output=True,
        check=True,
    )
    found = []
    for name in sorted(set(listed.stdout.decode().split("\0")) - {""}):
        path = Path(name)
        if path.suffix.lower() in _DATA_SUFFIXES:
            found.append(f"{name}: formato de dados")
        elif path in _NUMBERS:
            if not _only_numbers(root / path, _NUMBERS[path]):
                found.append(f"{name}: não tem só tempos e contagens")
        elif path.is_relative_to(_REAL_FOLDER) and path.suffix not in _REAL_FOLDER_SUFFIXES:
            found.append(f"{name}: evals/real só pode ter código e documentação")
        elif (root / path).is_file() and _CODE.search((root / path).read_bytes()):
            found.append(f"{name}: tem código de avaliação ou de restaurante real")
    return found


def _only_numbers(path: Path, load: Callable[[Path], object]) -> bool:
    try:
        load(path)
    except ValidationError:
        return False
    return True


def main() -> int:
    found = leaks(Path(__file__).resolve().parents[2])
    print("\n".join(found) or "Nenhum dado real encontrado.")
    return bool(found)


if __name__ == "__main__":
    raise SystemExit(main())
