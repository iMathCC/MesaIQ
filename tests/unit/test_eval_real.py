"""Preparation of the real reviews. Every row here is invented and written during the test."""

import csv
import json
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import pytest
from evals.real import prepare as prepare_module
from evals.real.guard import leaks
from evals.real.prepare import HEADER, prepare
from evals.real.profile import main as profile_main
from evals.real.source import Source, SourceError, run_safely

from mesaiq.application.dtos.import_reviews import RowErrorDetail
from mesaiq.application.use_cases.import_reviews import parse_review
from mesaiq.infrastructure.parsers.csv_review_parser import CsvReviewParserImpl

ROOT = Path(__file__).resolve().parents[2]
COLUMNS = [
    "review_id",
    "user_pt_id",
    "user_pt_name",
    "user_in_name",
    "text",
    "rating",
    "created_at",
    "res_id",
    "res_name",
    "res_address_full",
    "text_language",
    "text_translation_pt",
    "text_translation_en",
]
PRIVATE = {
    "user_pt_id": "777000111",
    "user_pt_name": "Pessoa Inventada",
    "user_in_name": "Invented Person",
    "res_name": "Tasca Inventada",
    "res_address_full": "Rua Inventada, 9",
    "text_translation_en": "Invented translation",
}
type Rows = list[dict[str, str]]


def row(number: int, restaurant: int = 1, **changes: str) -> dict[str, str]:
    text = f"Comentário inventado {number}"
    return {
        **PRIVATE,
        "review_id": str(555_000_000 + number),
        "text": text,
        "rating": "4.0",
        "created_at": "2019-03-02",
        "res_id": str(888_000_000 + restaurant),
        "text_language": "pt",
        "text_translation_pt": text,
        **changes,
    }


def write(path: Path, rows: Rows, tail: bytes = b"") -> Source:
    with path.open("w", encoding="utf-8", errors="surrogateescape", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    with path.open("ab") as raw:
        raw.write(tail)
    return Source(path)


def good_rows() -> Rows:
    """Four restaurants with 5 reviews, and one with 2."""
    rows = [row(10 * r + n, r) for r in range(1, 5) for n in range(5)]
    return [*rows, row(91, 9), row(92, 9)]


@pytest.fixture(autouse=True)
def small_sizes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prepare_module, "QUALITY_RANGE", (4, 8))
    monkeypatch.setattr(prepare_module, "VOLUME_SIZES", (3, 6, 12, 40))


@pytest.fixture
def run(tmp_path: Path) -> Callable[..., Path]:
    def _run(rows: Rows, *, out: str = "saida", tail: bytes = b"", overwrite: bool = False) -> Path:
        (tmp_path / "original").mkdir(exist_ok=True)
        source = write(tmp_path / "original" / "base.csv", rows, tail)
        prepare(source, tmp_path / out, tmp_path / "segredo.key", overwrite=overwrite)
        return tmp_path / out

    return _run


def read(path: Path) -> Rows:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def summary(folder: Path) -> dict[str, object]:
    found: dict[str, object] = json.loads((folder / "resumo.json").read_text(encoding="utf-8"))
    return found


def test_only_the_five_fields_are_kept(run: Callable[..., Path]) -> None:
    out = run(good_rows())
    for path in out.iterdir():
        content = path.read_text(encoding="utf-8")
        for private in (*PRIVATE.values(), "555000", "888000"):
            assert private not in content
    reviews = read(out / "qualidade-01.csv")
    assert tuple(reviews[0]) == HEADER
    assert len(reviews) == 5
    assert {review["restaurant_name"] for review in reviews} == {"Restaurante 01"}
    assert len({review["restaurant_id"] for review in reviews}) == 1
    assert reviews[0]["reviewed_at"] == "2019-03-02"
    assert reviews[0]["rating"] == "4"


def test_each_volume_starts_with_the_smaller_one(run: Callable[..., Path]) -> None:
    out = run(good_rows())
    small, medium, large = (read(out / f"volume-{size:05}.csv") for size in (3, 6, 12))
    assert (len(small), len(medium), len(large)) == (3, 6, 12)
    assert large[:6] == medium
    assert medium[:3] == small
    assert {review["restaurant_name"] for review in large} == {"Restaurante artificial"}
    assert len({review["restaurant_id"] for review in large}) > 1
    # There are only 22 reviews, so the largest size is not written.
    assert not (out / "volume-00040.csv").exists()


def test_the_result_depends_only_on_the_input_the_secret_and_the_seed(
    run: Callable[..., Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def files(folder: Path) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in folder.iterdir()}

    first = files(run(good_rows()))
    assert files(run(good_rows(), out="outra")) == first
    monkeypatch.setattr(prepare_module, "SEED", "outra")
    assert files(run(good_rows(), out="semente"))["volume-00012.csv"] != first["volume-00012.csv"]
    monkeypatch.undo()
    (tmp_path / "segredo.key").write_bytes(b"x" * 32)
    monkeypatch.setattr(prepare_module, "QUALITY_RANGE", (4, 8))
    monkeypatch.setattr(prepare_module, "VOLUME_SIZES", (3, 6, 12, 40))
    codes = {
        review["external_id"] for review in read(run(good_rows(), out="s") / "volume-00012.csv")
    }
    assert not codes & {
        review["external_id"] for review in read(tmp_path / "saida/volume-00012.csv")
    }


def test_each_discard_is_counted_once_by_reason(run: Callable[..., Path]) -> None:
    bad = [
        row(101, text="  "),
        row(102, text_language="en"),
        row(103, text_language=""),
        row(104, rating="3.5"),
        row(105, rating="0"),
        row(106, rating="ótimo"),
        row(107, created_at="2019-02-30"),
        row(108, created_at=""),
        row(109, res_id=""),
        row(110, text="com nulo \x00 aqui"),
        row(111, text="byte solto \udce9 aqui"),
        row(10, text="Outro texto, mesmo id"),
        row(112, text="Comentário inventado 10"),
    ]
    tail = b'1,2,3\r\n4,"a"b,c\r\n'
    found = summary(run([*good_rows(), *bad], tail=tail))
    assert found["descartes"] == {
        "sem texto": 1,
        "outro idioma ou idioma não detectado": 2,
        "nota quebrada": 1,
        "nota inválida": 2,
        "data inválida": 2,
        "sem identificador": 1,
        "caractere que o banco não aceita": 2,
        "id repetido": 1,
        "texto repetido": 1,
        "linha quebrada": 2,
    }
    assert found["registros"] == 22 + 13 + 2
    assert found["aproveitadas"] == 22


def test_mesaiq_reads_the_file_with_quotes_and_line_breaks(run: Callable[..., Path]) -> None:
    difficult = 'Disse "volto já",\r\ne não voltou;\n\n=1+1 👍 ação'
    rows = [row(10 * r + n, r) for r in range(1, 4) for n in range(5)]
    rows[0]["text"] = difficult
    out = run(rows)
    contents = []
    for path in out.glob("qualidade-*.csv"):
        for raw in CsvReviewParserImpl().parse(path.read_bytes()):
            review = parse_review(raw, UUID(int=1))
            assert not isinstance(review, RowErrorDetail)
            contents.append(review.content)
    assert len(contents) == 15
    assert difficult in contents


def test_too_few_restaurants_stop_the_preparation(run: Callable[..., Path], tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="só 2 restaurantes"):
        run([row(10 * r + n, r) for r in (1, 2) for n in range(5)])
    assert list((tmp_path / "saida").iterdir()) == []


def test_files_are_private_and_not_overwritten(run: Callable[..., Path], tmp_path: Path) -> None:
    out = run(good_rows())
    assert stat.S_IMODE(out.stat().st_mode) == 0o700
    for path in (*out.iterdir(), tmp_path / "segredo.key"):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    secret = (tmp_path / "segredo.key").read_bytes()
    with pytest.raises(SourceError, match="--overwrite"):
        run(good_rows())
    run(good_rows()[:20], overwrite=True)
    assert summary(out)["aproveitadas"] == 20
    assert (tmp_path / "segredo.key").read_bytes() == secret


def test_an_open_folder_is_refused(run: Callable[..., Path], tmp_path: Path) -> None:
    (tmp_path / "saida").mkdir()
    (tmp_path / "saida").chmod(0o755)
    with pytest.raises(SourceError, match="700"):
        run(good_rows())


@pytest.mark.parametrize("marker", ["folder", "file"])
def test_a_repository_is_refused(tmp_path: Path, marker: str) -> None:
    (tmp_path / "original").mkdir()
    source = write(tmp_path / "original" / "base.csv", good_rows())
    repository = tmp_path / "repo"
    repository.mkdir()
    if marker == "folder":
        (repository / ".git").mkdir()
    else:  # a worktree
        (repository / ".git").write_text("gitdir: x")
    (tmp_path / "atalho").symlink_to(repository)
    outside = tmp_path / "fora"
    for target, secret in (
        (repository / "a" / "b", tmp_path / "s.key"),
        (tmp_path / "atalho" / "a", tmp_path / "s.key"),
        (outside, repository / "s.key"),
    ):
        with pytest.raises(SourceError, match="repositório Git"):
            prepare(source, target, secret)
    assert [path.name for path in repository.iterdir()] == [".git"]
    assert not outside.exists()


def test_the_folder_of_the_original_is_refused(tmp_path: Path) -> None:
    source = write(tmp_path / "base.csv", good_rows())
    with pytest.raises(SourceError, match="arquivo original"):
        prepare(source, tmp_path / "x", tmp_path / "s.key")


def test_failures_do_not_show_the_content(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = write(tmp_path / "base.csv", good_rows())

    def work() -> None:
        for number, found in enumerate(source.rows()):
            if number == 2:
                raise ValueError(found["text"])

    assert run_safely(work, source) == 1
    shown = capsys.readouterr()
    assert shown.out == ""
    assert shown.err == "Erro ValueError, na linha 4 do arquivo.\n"


@pytest.mark.parametrize("header", ["Pessoa Inventada,b", "review_id,text"])
def test_a_strange_header_is_not_shown(tmp_path: Path, header: str) -> None:
    (tmp_path / "base.csv").write_text(f"{header}\n1,2\n")
    with pytest.raises(SourceError) as caught:
        list(Source(tmp_path / "base.csv").rows())
    assert "Inventada" not in str(caught.value)


def test_the_profile_shows_only_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    misplaced = "Pessoa Inventada"
    rows = [
        *good_rows(),
        row(200, rating=misplaced, text_language=misplaced, created_at=misplaced),
        row(201, rating="3.5", text_language="en"),
    ]
    write(tmp_path / "base.csv", rows, b"1,2\r\n")
    monkeypatch.setattr(sys, "argv", ["profile", str(tmp_path / "base.csv")])
    assert profile_main() == 0
    shown = capsys.readouterr().out
    assert "Registros: 25. Quebrados: 1." in shown
    assert "('pt', 22), ('(fora do padrão)', 1), ('en', 1)" in shown
    assert "('9999-99-99', 23), ('(fora do padrão)', 1)" in shown
    for private in (*PRIVATE.values(), "Comentário", "555000", "888000"):
        assert private not in shown


# --- Git ------------------------------------------------------------------------------------


def test_the_repository_has_no_real_data() -> None:
    assert leaks(ROOT) == []


def test_the_guard_finds_real_data(run: Callable[..., Path], tmp_path: Path) -> None:
    prepared = read(run(good_rows()) / "volume-00003.csv")[0]
    repository = tmp_path / "repo"
    (repository / "evals/real").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repository)], check=True)  # noqa: S603, S607
    (repository / "ok.md").write_text("Texto sem dados, com o prefixo zr- solto.")
    assert leaks(repository) == []
    (repository / "notas.md").write_text(f"veja {prepared['external_id']}")
    (repository / "x.jsonl").write_text(json.dumps({"id": prepared["restaurant_id"]}))
    (repository / "a.CSV").write_text("a,b")
    (repository / "evals/real/resumo.json").write_text("{}")
    assert [found.split(":")[0] for found in leaks(repository)] == [
        "a.CSV",
        "evals/real/resumo.json",
        "notas.md",
        "x.jsonl",
    ]


@pytest.mark.parametrize(
    "path",
    ["a.csv", "evals/real/volume-01000.csv", "segredo.key", "preparado/resumo.json", "zomato/x"],
)
def test_git_ignores_the_real_files(path: str) -> None:
    done = subprocess.run(["git", "check-ignore", "-q", path], cwd=ROOT, check=False)  # noqa: S603, S607
    assert done.returncode == 0
