"""Turn the Zomato file into files that MesaIQ imports, without names or original ids.

uv run python -m evals.real.prepare "<file>.csv" ~/dados/zomato/preparado \\
    --secret ~/dados/zomato/segredo.key

The output still has real texts, which may name people: it must never leave this computer.
The rules and the seed are explained in evals/real/README.md.
"""

import argparse
import csv
import hashlib
import hmac
import json
import os
import secrets
import stat
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from heapq import heappush, heappushpop
from pathlib import Path
from typing import TextIO
from uuid import UUID

from evals.real.source import Source, SourceError, run_safely
from mesaiq.application.dtos.import_reviews import RowErrorDetail
from mesaiq.application.use_cases.import_reviews import parse_review
from mesaiq.domain.exceptions import InvalidCharacterError
from mesaiq.domain.validation import ensure_storable_text
from mesaiq.infrastructure.parsers.csv_review_parser import CsvReviewParserImpl

SEED = "mesaiq-1.3"
QUALITY_RESTAURANTS = 3
QUALITY_RANGE = (500, 2000)  # reviews left after every discard, both ends included
VOLUME_SIZES = (1_000, 5_000, 10_000, 30_000)

SOURCE_SYSTEM = "zomato-pt"
REVIEW_PREFIX, RESTAURANT_PREFIX = "zr-", "zs-"  # evals/real/guard.py looks for them
HEADER = (
    "source_system",
    "external_id",
    "rating",
    "content",
    "reviewed_at",
    "restaurant_id",
    "restaurant_name",
)
VOLUME_NAME = "Restaurante artificial"
SUMMARY = "resumo.json"
_SECRET_BYTES = 32
_WHOLE_RATINGS = {f"{rating}{end}": rating for rating in range(1, 6) for end in ("", ".0")}
_HALF_RATINGS = {f"{rating}.5" for rating in range(1, 5)}


@dataclass(frozen=True)
class PreparedReview:
    code: str
    restaurant: str
    rating: int
    text: str
    day: str


class Coder:
    """Codes that only who has the secret can link to the original ids."""

    def __init__(self, secret: bytes) -> None:
        self._secret = secret

    def _digest(self, *parts: str) -> str:
        message = "\x1f".join(parts).encode("utf-8", "surrogateescape")
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()

    def review(self, original: str) -> str:
        return REVIEW_PREFIX + self._digest("review", original)[:32]

    def restaurant(self, original: str) -> str:
        return RESTAURANT_PREFIX + self._digest("restaurant", original)[:32]

    def rank(self, seed: str, purpose: str, code: str) -> str:
        """The position of an item in a draw: the lowest ones are drawn."""
        return self._digest("draw", seed, purpose, code)


def accepted(source: Source, coder: Coder, discards: Counter[str]) -> Iterator[PreparedReview]:
    """Yield what can be used. Each discarded record is counted once, by its first problem."""
    discards.clear()
    ids: set[str] = set()
    texts: set[bytes] = set()
    for row in source.rows():
        text = row["text"].strip()
        problem = _problem(row, text)
        code = coder.review(row["review_id"].strip())
        digest = hashlib.blake2b(text.encode("utf-8", "surrogateescape"), digest_size=16).digest()
        if not problem and code in ids:
            problem = "id repetido"
        if not problem and digest in texts:
            problem = "texto repetido"
        if problem:
            discards[problem] += 1
            continue
        ids.add(code)
        texts.add(digest)
        yield PreparedReview(
            code=code,
            restaurant=coder.restaurant(row["res_id"].strip()),
            rating=_WHOLE_RATINGS[row["rating"].strip()],
            text=text,
            day=date.fromisoformat(row["created_at"].strip()).isoformat(),
        )
    if source.broken:
        discards["linha quebrada"] = source.broken


def _problem(row: dict[str, str], text: str) -> str | None:
    if not text:
        return "sem texto"
    # The language is the one detected in ``text``, which is the original (see the README).
    if row["text_language"].strip() != "pt":
        return "outro idioma ou idioma não detectado"
    rating = row["rating"].strip()
    if rating in _HALF_RATINGS:
        return "nota quebrada"
    if rating not in _WHOLE_RATINGS:
        return "nota inválida"
    try:
        date.fromisoformat(row["created_at"].strip())
    except ValueError:
        return "data inválida"
    if not row["review_id"].strip() or not row["res_id"].strip():
        return "sem identificador"
    try:
        ensure_storable_text("text", text)
    except InvalidCharacterError:
        return "caractere que o banco não aceita"
    return None


def select(
    source: Source, coder: Coder, seed: str
) -> tuple[list[PreparedReview], list[str], int, Counter[str]]:
    """The volume reviews in order, the restaurants drawn, how many could be, and discards."""
    discards: Counter[str] = Counter()
    per_restaurant: Counter[str] = Counter()
    # The lowest ranks, highest first: each size is the start of the next one.
    lowest: list[tuple[int, str, PreparedReview]] = []
    for review in accepted(source, coder, discards):
        per_restaurant[review.restaurant] += 1
        entry = (-int(coder.rank(seed, "volume", review.code), 16), review.code, review)
        if len(lowest) < VOLUME_SIZES[-1]:
            heappush(lowest, entry)
        else:
            heappushpop(lowest, entry)
    volume = [entry[2] for entry in sorted(lowest, key=lambda entry: -entry[0])]
    low, high = QUALITY_RANGE
    eligible = [code for code, count in per_restaurant.items() if low <= count <= high]
    if len(eligible) < QUALITY_RESTAURANTS:
        raise SourceError(f"só {len(eligible)} restaurantes têm de {low} a {high} textos")
    drawn = sorted(eligible, key=lambda code: coder.rank(seed, "quality", code))
    return volume, drawn[:QUALITY_RESTAURANTS], len(eligible), discards


# --- Files ----------------------------------------------------------------------------------


def refuse_repository(path: Path) -> None:
    """Real reviews must not be one ``git add`` away from being published."""
    resolved = path.expanduser().resolve()
    if any((folder / ".git").exists() for folder in (resolved, *resolved.parents)):
        raise SourceError("o destino e o segredo não podem ficar dentro de um repositório Git")


def private_folder(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if stat.S_IMODE(path.stat().st_mode) != 0o700:
        raise SourceError("a pasta de destino já existe e não tem permissão 700")


def load_secret(path: Path) -> bytes:
    """Read the secret, or create it once. It is never replaced."""
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if stat.S_IMODE(path.stat().st_mode) != 0o600:
            raise SourceError("o arquivo do segredo não tem permissão 600") from None
    else:
        with os.fdopen(descriptor, "wb") as file:
            file.write(secrets.token_bytes(_SECRET_BYTES))
    secret = path.read_bytes()
    if len(secret) != _SECRET_BYTES:
        raise SourceError("o arquivo do segredo não tem o tamanho esperado")
    return secret


def write_reviews(path: Path, reviews: Iterable[PreparedReview], name: str) -> int:
    """Write through a temporary file, so that a failure leaves no half file with the name."""
    temporary = path.with_name(f".{path.name}.tmp")
    count = 0
    with _private_file(temporary) as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(HEADER)
        for review in reviews:
            writer.writerow(
                (
                    SOURCE_SYSTEM,
                    review.code,
                    review.rating,
                    review.text,
                    review.day,
                    review.restaurant,
                    name,
                )
            )
            count += 1
    temporary.replace(path)
    return count


def _private_file(path: Path) -> TextIO:
    path.unlink(missing_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    return os.fdopen(descriptor, "w", encoding="utf-8", newline="")


def check_importable(path: Path, expected: int) -> None:
    """Read the file as MesaIQ does. Says how many rows failed, never which."""
    rows = CsvReviewParserImpl().parse(path.read_bytes())
    refused = sum(isinstance(parse_review(row, UUID(int=0)), RowErrorDetail) for row in rows)
    if refused or len(rows) != expected:
        raise SourceError(f"o MesaIQ leria {len(rows) - refused} de {expected} avaliações")


def prepare(source: Source, target: Path, secret: Path, *, overwrite: bool = False) -> None:
    target, secret = target.expanduser(), secret.expanduser()
    refuse_repository(target)
    refuse_repository(secret)
    if target.resolve().is_relative_to(source.path.resolve().parent):
        raise SourceError("o destino não pode ficar na pasta do arquivo original")
    os.umask(0o077)
    private_folder(target)
    qualities = [target / f"qualidade-{n:02}.csv" for n in range(1, QUALITY_RESTAURANTS + 1)]
    volumes = {size: target / f"volume-{size:05}.csv" for size in VOLUME_SIZES}
    existing = [p for p in (*qualities, *volumes.values(), target / SUMMARY) if p.exists()]
    if existing and not overwrite:
        raise SourceError("o destino já tem arquivos; use --overwrite para trocá-los")
    coder = Coder(load_secret(secret))

    volume, drawn, eligible, discards = select(source, coder, SEED)
    for path in existing:  # a size that is no longer reached must not leave its old file
        path.unlink()
    chosen: dict[str, list[PreparedReview]] = {code: [] for code in drawn}
    # A second reading, instead of keeping the whole file in memory.
    for review in accepted(source, coder, Counter()):
        if review.restaurant in chosen:
            chosen[review.restaurant].append(review)

    sizes: dict[str, int] = {}
    for number, (path, reviews) in enumerate(zip(qualities, chosen.values(), strict=True), 1):
        sizes[path.name] = write_reviews(path, reviews, f"Restaurante {number:02}")
    for size, path in volumes.items():
        if size <= len(volume):
            sizes[path.name] = write_reviews(path, volume[:size], VOLUME_NAME)
    for name, count in sizes.items():
        check_importable(target / name, count)

    kept = source.records - discards.total()
    summary = {
        "semente": SEED,
        "registros": source.records,
        "descartes": dict(discards.most_common()),
        "aproveitadas": kept,
        "restaurantes_no_sorteio": eligible,
        "arquivos": sizes,
    }
    with _private_file(target / SUMMARY) as file:
        json.dump(summary, file, ensure_ascii=False, indent=2)

    print(f"Registros: {source.records}. Aproveitadas: {kept}. Descartes:")
    for reason, count in discards.most_common():
        print(f"  {reason}: {count}")
    print(f"Qualidade: {len(drawn)} restaurantes, sorteados entre {eligible}.")
    print(f"  {sum(map(len, chosen.values()))} avaliações ao todo.")
    print(f"Volume: máximo possível, {kept}. Restaurantes misturados em cada tamanho:")
    for size, path in volumes.items():
        if path.name in sizes:
            mixed = len({review.restaurant for review in volume[:size]})
            print(f"  {size}: {mixed} restaurantes, {path.stat().st_size / 2**20:.1f} MiB")
        else:
            print(f"  {size}: não há avaliações suficientes")


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepara as avaliações reais.")
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--secret", type=Path, required=True, help="criado se não existir")
    parser.add_argument("--overwrite", action="store_true", help="troca os arquivos gerados")
    args = parser.parse_args()
    source = Source(args.source)
    return run_safely(
        lambda: prepare(source, args.target, args.secret, overwrite=args.overwrite), source
    )


if __name__ == "__main__":
    raise SystemExit(main())
