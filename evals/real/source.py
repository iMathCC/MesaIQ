"""Read the Zomato file in parts, without ever showing its content.

The reviews are real. Nothing here may print, log or raise with a text, a name or an id: a
failure tells only the type of the error and the line of the file.
"""

import csv
import re
import resource
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

REQUIRED_COLUMNS = (
    "review_id",
    "text",
    "rating",
    "created_at",
    "res_id",
    "text_language",
    "text_translation_pt",
    "text_translation_en",
)
_COLUMN_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,60}")
_FIELD_LIMIT = 10 * 1024 * 1024


class SourceError(Exception):
    """A problem described by a fixed message, which is safe to show."""


@dataclass
class Source:
    """The records of the file, and how many lines could not be read."""

    path: Path
    line: int = 0  # last line read; the only thing a failure tells about the file
    broken: int = 0
    records: int = 0
    columns: list[str] = field(default_factory=list)

    def rows(self) -> Iterator[dict[str, str]]:
        """Yield the whole records. A broken one is counted and skipped."""
        self.line = self.broken = self.records = 0
        csv.field_size_limit(_FIELD_LIMIT)
        # Bytes that are not UTF-8 become lone surrogates, which ensure_storable_text refuses.
        with self.path.open(encoding="utf-8-sig", errors="surrogateescape", newline="") as file:
            reader = csv.reader(file, strict=True)
            self.columns = next(reader, [])
            # The header is shown in the profile, so it must be made of names, not of data.
            strange = [
                f"{position} ({len(name)} caracteres)"
                for position, name in enumerate(self.columns, start=1)
                if not _COLUMN_NAME.fullmatch(name)
            ]
            if strange:
                raise SourceError(f"nomes de coluna inesperados, nas posições {strange[:5]}")
            if len(set(self.columns)) != len(self.columns):
                raise SourceError("o cabeçalho tem colunas repetidas")
            if missing := set(REQUIRED_COLUMNS) - set(self.columns):
                raise SourceError(f"faltam colunas: {', '.join(sorted(missing))}")
            while True:
                try:
                    values = next(reader)
                except StopIteration:
                    return
                except csv.Error:
                    self.records += 1
                    self.broken += 1
                    continue
                finally:
                    self.line = reader.line_num
                if not values:
                    continue
                self.records += 1
                if len(values) != len(self.columns):
                    self.broken += 1
                    continue
                yield dict(zip(self.columns, values, strict=True))


def run_safely(work: Callable[[], None], source: Source | None = None) -> int:
    """Run a script and hide the message and the traceback of an unexpected error."""
    start = time.perf_counter()
    try:
        work()
    except SourceError as exc:
        print(f"Erro: {exc}.", file=sys.stderr)
        return 1
    except Exception as exc:
        line = source.line if source else 0
        print(f"Erro {type(exc).__name__}, na linha {line} do arquivo.", file=sys.stderr)
        return 1
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(f"Tempo: {time.perf_counter() - start:.1f} s. Pico de memória: {peak:.0f} MiB.")
    return 0
