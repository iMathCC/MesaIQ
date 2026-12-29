"""Describe the Zomato file with counts only.

uv run python -m evals.real.profile "<file>.csv"
"""

import argparse
import re
from array import array
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from evals.real.source import Source, run_safely

THRESHOLDS = (200, 500, 1000, 2000)
# Only these shapes are shown. Anything else could be a text in the wrong column.
_LANGUAGE = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z]{2,4})?")
_RATING = re.compile(r"\d{1,2}(\.\d{1,2})?")
_NUMBER = re.compile(r"-?\d+(\.\d+)?")
_DATE = re.compile(r"[\d:.+\-/ TZ]{1,35}")
_EMPTY = "(vazio)"
_UNEXPECTED = "(fora do padrão)"


def shown(value: str, shape: re.Pattern[str]) -> str:
    """The value itself, only if it has the expected shape."""
    if not value.strip():
        return _EMPTY
    return value if shape.fullmatch(value) else _UNEXPECTED


def date_shape(value: str) -> str:
    """The format of a date, with every digit replaced by 9."""
    known = shown(value, _DATE)
    return re.sub(r"\d", "9", known) if known == value else known


class Profile:
    """Counts of the whole file."""

    def __init__(self) -> None:
        self.filled: Counter[str] = Counter()
        self.numeric: Counter[str] = Counter()
        self.languages: Counter[str] = Counter()
        self.ratings: Counter[str] = Counter()
        self.ratings_pt: Counter[str] = Counter()
        self.date_shapes: Counter[str] = Counter()
        self.first: datetime | None = None
        self.last: datetime | None = None
        self.years: Counter[int] = Counter()
        self.lengths = array("I")
        self.lengths_pt = array("I")
        self.translations: defaultdict[str, Counter[str]] = defaultdict(Counter)
        self.restaurants: Counter[str] = Counter()
        self.restaurants_pt: Counter[str] = Counter()
        self.repeated: Counter[str] = Counter()
        self._ids: set[int] = set()
        self._texts: set[int] = set()
        self._rows: set[int] = set()

    def add(self, row: dict[str, str]) -> None:
        for name, value in row.items():
            if value.strip():
                self.filled[name] += 1
                self.numeric[name] += bool(_NUMBER.fullmatch(value))
        language = shown(row["text_language"], _LANGUAGE)
        text = row["text"].strip()
        portuguese = language == "pt" and bool(text)
        self.languages[language] += 1
        self.ratings[shown(row["rating"], _RATING)] += 1
        self.restaurants[row["res_id"]] += 1
        self._add_date(row["created_at"])
        self._count_repeated(row, text)
        if text:
            self.lengths.append(len(text))
            self._compare_translations(language, text, row)
        if portuguese:
            self.lengths_pt.append(len(text))
            self.ratings_pt[shown(row["rating"], _RATING)] += 1
            self.restaurants_pt[row["res_id"]] += 1

    def _add_date(self, value: str) -> None:
        self.date_shapes[date_shape(value)] += 1
        try:
            moment = datetime.fromisoformat(value.strip()).replace(tzinfo=None)
        except ValueError:
            return
        self.years[moment.year] += 1
        self.first = min(self.first or moment, moment)
        self.last = max(self.last or moment, moment)

    def _count_repeated(self, row: dict[str, str], text: str) -> None:
        # Hashes instead of the values: less memory, and nothing to show by mistake.
        checks = [
            ("linhas inteiras", self._rows, tuple(row.values())),
            ("ids de avaliação", self._ids, row["review_id"]),
        ]
        if text:
            checks.append(("textos", self._texts, text))
        for name, seen, value in checks:
            key = hash(value)
            self.repeated[name] += key in seen
            seen.add(key)

    def _compare_translations(self, language: str, text: str, row: dict[str, str]) -> None:
        group = self.translations[language if language in ("pt", "en") else "outros"]
        group["textos"] += 1
        for target in ("pt", "en"):
            translation = row[f"text_translation_{target}"].strip()
            if not translation:
                group[f"{target} vazia"] += 1
            elif translation == text:
                group[f"{target} igual ao texto"] += 1
            else:
                group[f"{target} diferente do texto"] += 1

    def show(self, source: Source) -> None:
        print(f"Registros: {source.records}. Quebrados: {source.broken}. Linhas: {source.line}.")
        print("Colunas (preenchidas, numéricas):")
        for name in source.columns:
            print(f"  {name}: {self.filled[name]}, {self.numeric[name]}")
        with_text = len(self.lengths)
        print(f"Com texto: {with_text}. Sem texto: {self.languages.total() - with_text}.")
        print(f"Idiomas: {self.languages.most_common()}")
        print(f"Notas: {sorted(self.ratings.items())}")
        print(f"Notas dos textos em português: {sorted(self.ratings_pt.items())}")
        print(f"Formatos de data: {self.date_shapes.most_common(10)}")
        print(f"Período: {self.first} a {self.last}. Por ano: {sorted(self.years.items())}")
        for name, lengths in (("todos", self.lengths), ("português", self.lengths_pt)):
            print(f"Tamanho dos textos, {name}: {size_summary(lengths)}")
        print(f"Repetidos, além do primeiro: {dict(self.repeated)}")
        for language, group in sorted(self.translations.items()):
            print(f"Traduções, texto em {language}: {dict(sorted(group.items()))}")
        print(f"Restaurantes: {len(self.restaurants)}; com português: {len(self.restaurants_pt)}.")
        for threshold in THRESHOLDS:
            enough = sum(count >= threshold for count in self.restaurants_pt.values())
            print(f"  com ao menos {threshold} textos em português: {enough}")


def size_summary(lengths: "array[int]") -> str:
    if not lengths:
        return "nenhum"
    ordered = sorted(lengths)
    p95 = ordered[-(-len(ordered) * 95 // 100) - 1]
    return f"mediana {ordered[len(ordered) // 2]}, p95 {p95}, máximo {ordered[-1]} caracteres"


def main() -> int:
    parser = argparse.ArgumentParser(description="Perfil da base, só com contagens.")
    parser.add_argument("source", type=Path)
    source = Source(parser.parse_args().source)

    def work() -> None:
        profile = Profile()
        for row in source.rows():
            profile.add(row)
        profile.show(source)

    return run_safely(work, source)


if __name__ == "__main__":
    raise SystemExit(main())
