"""Search quality with real reviews: queue, labeling and sums. Every text here is invented."""

import json
import os
import pty
import re
import select
import signal
import stat
import subprocess
import sys
import termios
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from itertools import pairwise
from pathlib import Path

import pytest
from evals.real import quality_files, quality_score
from evals.real.guard import leaks
from evals.real.quality_files import (
    ANSWERS,
    ORIGIN,
    QUEUE,
    RESULTS_PATH,
    Answer,
    Answers,
    Given,
    Origin,
    Queue,
    QueueItem,
    Results,
    read_answers,
    read_private,
    read_questions,
    run_quietly,
    write_private,
)
from evals.real.quality_label import assistant_reason, clean, label, pages, wrap
from evals.real.quality_score import (
    REPORT_PATH,
    collect,
    first_useful,
    mcnemar,
    render,
    score,
)
from evals.real.quality_search import (
    REPEATED,
    build_queue,
    commit_without_changes,
    fictional_files,
    read_files,
    refuse_labeled,
    texts_by_code,
)
from evals.real.source import SourceError
from evals.search.records import Method

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = read_questions()
SECRET = "Texto inventado que não pode aparecer"
COMMAND = [sys.executable, "-m", "evals.real.quality_label", "--folder"]
SCREEN = os.terminal_size((80, 24))
type Rankings = dict[tuple[int, Method], list[str]]


def rankings() -> Rankings:
    """Each search finds 5, two of them the same, and the words find nothing in question 7."""
    found: Rankings = {}
    for q in range(len(QUESTIONS)):
        found[q, "semantic"] = [f"c{q:02}{n}" for n in (4, 0, 3, 1, 2)]
        found[q, "text"] = [] if q == 7 else [f"c{q:02}{n}" for n in (6, 4, 5, 0, 7)]
    return found


def texts() -> dict[str, str]:
    codes = {code for ranking in rankings().values() for code in ranking}
    return {code: f"{SECRET} {code}" for code in codes}


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """What the search leaves in the private folder."""
    items, found, repeats = build_queue(QUESTIONS, texts(), rankings())
    folder = tmp_path / "qualidade"
    folder.mkdir(mode=0o700)
    write_private(folder / QUEUE, Queue(fictional=True, items=items))
    write_private(
        folder / ORIGIN,
        Origin(
            fictional=True,
            date="30/12/2026",
            commit="0123456789ab",
            reviews=300,
            found=found,
            repeats=repeats,
            fingerprints={item.id: item.fingerprint() for item in items},
        ),
    )
    return folder


def answer_all(folder: Path, choose: Callable[[QueueItem], Answer]) -> None:
    given = {
        item.id: Given(shown=item.fingerprint(), answer=choose(item))
        for item in read_private(folder / QUEUE, Queue).items
    }
    write_private(folder / ANSWERS, Answers(given=given))


# --- Questions and queue --------------------------------------------------------------------


def test_there_are_10_questions_for_each_restaurant(tmp_path: Path) -> None:
    assert len(QUESTIONS) == len({(q.restaurant, q.text) for q in QUESTIONS}) == 30
    assert QUESTIONS[0].text == "O atendimento dos garçons é bom?"
    assert QUESTIONS[-1].text == "Alguém se decepcionou com a visita?"
    changed = tmp_path / "perguntas.md"
    text = quality_files.QUESTIONS_PATH.read_text(encoding="utf-8")
    changed.write_text(text.replace("5. O lugar é barulhento?\n", ""), encoding="utf-8")
    with pytest.raises(SourceError):
        read_questions(changed)


def test_the_queue_has_each_result_once_and_20_again_in_the_end() -> None:
    items, found, repeats = build_queue(QUESTIONS, texts(), rankings())
    pairs = len({(q, code) for (q, _), codes in rankings().items() for code in codes})
    assert pairs == 29 * 8 + 5
    assert len(items) == pairs + REPEATED
    assert [item.id for item in items] == list(range(1, len(items) + 1))
    first = {(item.question, item.text) for item in items[:pairs]}
    assert len(first) == pairs
    assert set(repeats) == set(range(pairs + 1, pairs + REPEATED + 1))
    assert len(set(repeats.values())) == REPEATED
    assert max(repeats.values()) <= pairs // 2  # so that it does not come back at once
    for again, original in repeats.items():
        assert items[again - 1].fingerprint() == items[original - 1].fingerprint()
    # Every result can be traced back to its text.
    for result in found:
        code = rankings()[result.question, result.method][result.rank - 1]
        assert items[result.item - 1].text == texts()[code]


def test_the_order_does_not_tell_the_search() -> None:
    items, found, repeats = build_queue(QUESTIONS, texts(), rankings())
    swapped: Rankings = {
        (q, "text" if method == "semantic" else "semantic"): codes[::-1]
        for (q, method), codes in rankings().items()
    }
    # With the searches and the positions changed, whoever labels sees exactly the same.
    assert build_queue(QUESTIONS, texts(), swapped)[0] == items
    assert set(QueueItem.model_fields) == {"id", "question", "text"}
    # The questions and the searches are mixed, not one after the other.
    order = [item.question for item in items[: -len(repeats)]]
    assert sum(a != b for a, b in pairwise(order)) > len(order) * 0.9
    only = {
        method: {f.item for f in found if f.method == method} for method in ("semantic", "text")
    }
    from_mesaiq = sorted(only["semantic"] - only["text"])
    middle = len(order) / 2
    assert 0.35 < sum(item < middle for item in from_mesaiq) / len(from_mesaiq) < 0.65


# --- Files ----------------------------------------------------------------------------------


def test_files_are_private_and_answers_are_never_replaced(folder: Path) -> None:
    for name in (QUEUE, ORIGIN):
        assert stat.S_IMODE((folder / name).stat().st_mode) == 0o600
    refuse_labeled(folder, fictional=True)
    with pytest.raises(SourceError, match="outro tipo"):
        refuse_labeled(folder, fictional=False)
    write_private(folder / ANSWERS, Answers())
    with pytest.raises(SourceError, match="já tem respostas"):
        refuse_labeled(folder, fictional=True)


def test_a_folder_in_a_repository_or_open_to_others_is_refused(tmp_path: Path) -> None:
    (tmp_path / "repo/.git").mkdir(parents=True)
    with pytest.raises(SourceError, match="repositório Git"):
        quality_files.open_folder(tmp_path / "repo/qualidade")
    assert not (tmp_path / "repo/qualidade").exists()
    (tmp_path / "aberta").mkdir(mode=0o755)
    with pytest.raises(SourceError, match="700"):
        quality_files.open_folder(tmp_path / "aberta")
    created = quality_files.open_folder(tmp_path / "nova")
    assert stat.S_IMODE(created.stat().st_mode) == 0o700


def test_a_change_without_commit_stops_the_searches(tmp_path: Path) -> None:
    def git(*arguments: str) -> None:
        names = ["-c", "user.name=x", "-c", "user.email=x@example.com"]
        subprocess.run(["git", *names, *arguments], cwd=tmp_path, check=True)  # noqa: S603, S607

    git("init", "-q")
    (tmp_path / "perguntas.md").write_text("a")
    with pytest.raises(SourceError, match="sem commit"):
        commit_without_changes(tmp_path)
    git("add", ".")
    git("commit", "-qm", "a")
    assert re.fullmatch("[0-9a-f]{12}", commit_without_changes(tmp_path))
    (tmp_path / "perguntas.md").write_text("b")
    with pytest.raises(SourceError, match="sem commit"):
        commit_without_changes(tmp_path)


def test_the_rehearsal_has_three_fictional_files(tmp_path: Path) -> None:
    assert len(texts_by_code(fictional_files())) == 300
    with pytest.raises(SourceError, match=r"qualidade-01\.csv"):
        read_files(tmp_path)


@pytest.mark.parametrize("problem", [ValueError(SECRET), KeyError(SECRET)])
def test_an_error_shows_only_its_type(
    problem: Exception, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail() -> None:
        raise problem

    assert run_quietly(fail) == 1
    shown = capsys.readouterr()
    assert shown.out == ""
    assert shown.err == f"Erro {type(problem).__name__}.\n"


def test_a_broken_file_is_not_quoted(folder: Path) -> None:
    (folder / QUEUE).write_text(json.dumps({"fictional": True, "items": [SECRET]}))
    with pytest.raises(SourceError) as error:
        read_private(folder / QUEUE, Queue)
    assert SECRET not in str(error.value)
    assert error.value.__suppress_context__


# --- Text on the screen ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("bom \x1b[31mvermelho\x1b[0m", "bom vermelho"),
        ("a\x1b[2J\x1b[Hb", "ab"),
        ("a\x1b]0;título\x07b", "ab"),
        ("a\x1b]52;c;ZGFkb3M=\x1b\\b", "ab"),
        ("a\x9b31mb\x9d0;t\x9cc", "abc"),
        ("a\x1b]sem fim", "asem fim"),
        ("a\x1bPq#0\x1b\\b\x1bcc", "abc"),
        ("x\x07\x08\x00\x7f\x1by\x1b", "x"),
        ("inverte\u202e\u2066 aqui\u200b", "inverte aqui"),
        ("um\r\ndois\rtrês\u2028quatro\tcinco", "um\ndois\ntrês\nquatro cinco"),
        ("não é ótimo 😀 €5", "não é ótimo 😀 €5"),
        ("solto \ud800!", "solto !"),
    ],
)
def test_the_text_cannot_command_the_terminal(text: str, expected: str) -> None:
    assert clean(text) == expected


def test_lines_fit_and_no_word_is_lost() -> None:
    text = "palavra " * 50 + "x" * 95 + "\n\n😀😀😀😀😀😀 fim"
    lines = wrap(text, 40)
    assert all(len(line) + line.count("😀") <= 40 for line in lines)
    assert "".join(lines).replace(" ", "") == re.sub(r"\s", "", text)
    assert "" in lines  # the blank line between the paragraphs


def test_a_long_text_is_shown_whole_in_pages() -> None:
    words = [f"palavra{n}" for n in range(600)]
    item = QueueItem(id=1, question="Pergunta inventada?", text=" ".join(words))
    screens = pages(item, 11, 280, None, SCREEN)
    assert len(screens) > 1
    for screen in screens:
        assert screen.startswith("[12 de 280]")
        assert "Pergunta inventada?" in screen
        assert screen.count("\n") < SCREEN.lines - 1
    assert re.findall(r"palavra\d+", "\n".join(screens)) == words


# --- Keys -----------------------------------------------------------------------------------


class Person:
    """Presses the keys given, and keeps what was shown and saved."""

    def __init__(self, items: Sequence[QueueItem], given: Mapping[int, Given] | None = None):
        self.items = items
        self.saved = dict(given or {})
        self.saves = 0
        self.screens: list[str] = []

    def press(self, keys: str) -> int:
        pressed: Iterator[str] = iter(keys)

        def save(answers: Mapping[int, Given]) -> None:
            self.saved = dict(answers)
            self.saves += 1

        return label(
            self.items, self.saved, save, lambda: next(pressed), self.screens.append, lambda: SCREEN
        )

    def answers(self) -> str:
        return "".join(self.saved[i.id].answer if i.id in self.saved else "_" for i in self.items)


def queue(count: int = 4) -> list[QueueItem]:
    return [QueueItem(id=n, question="P?", text=f"texto {n}") for n in range(1, count + 1)]


def test_every_answer_is_saved_and_the_labeling_goes_on() -> None:
    person = Person(queue())
    assert person.press("sNq") == 2
    assert (person.answers(), person.saves) == ("sn__", 2)
    assert person.press("?q") == 1
    assert person.screens[-2].startswith("[3 de 4]")
    assert person.press("sq") == 0
    assert person.answers() == "sn?s"
    assert person.screens[-1].startswith("Todos os itens têm resposta.")


def test_going_back_changes_the_answer_and_returns_to_the_next_one() -> None:
    person = Person(queue())
    assert person.press("ssvnq") == 2
    assert person.answers() == "sn__"
    assert "resposta atual: s" in person.screens[3]
    assert person.screens[-1].startswith("[3 de 4]")
    # Also from the end, and never before the first.
    assert person.press("ssvnq") == 0
    assert person.answers() == "snsn"
    assert person.press("vvvvvvsq") == 0
    assert person.answers() == "snsn"


def test_other_keys_do_nothing() -> None:
    person = Person(queue())
    assert person.press("x1\x1b[A\nq") == 4
    assert person.saves == 0


def test_a_long_text_has_to_be_seen_until_the_end() -> None:
    long = QueueItem(id=1, question="P?", text="palavra " * 400)
    person = Person([long, *queue()[1:]])
    count = len(pages(long, 0, 4, None, SCREEN))
    assert person.press("s" + "n" * 3 + "q") == 4
    assert person.press(" " * (count - 1) + "nq") == 3
    assert person.answers() == "n___"


def test_the_screen_has_no_hint(folder: Path) -> None:
    items = read_private(folder / QUEUE, Queue).items
    origin = read_private(folder / ORIGIN, Origin)
    again, first = next(iter(origin.repeats.items()))
    shown, original = (
        pages(items[number - 1], number - 1, len(items), None, SCREEN)[0].split("\n", 1)
        for number in (again, first)
    )
    assert shown[1] == original[1]  # an item shown again differs only in the count
    assert shown[0] == f"[{again} de {len(items)}]"
    for hint in ("semantic", "MesaIQ", "palavras", "posição", "Restaurante", "repetid"):
        assert hint not in "\n".join(shown)


# --- Where it can run -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("environment", "ancestors", "refused"),
    [
        ({"CLAUDECODE": "1"}, [], True),
        ({"AI_AGENT": "x"}, [], True),
        ({}, ["bash", "claude"], True),
        ({"TERM_PROGRAM": "vscode"}, [], True),
        ({}, ["bash", "code"], True),
        ({"TERM_PROGRAM": "gnome"}, ["bash", "gnome-terminal-", "systemd"], False),
    ],
)
def test_an_assistant_is_detected(
    environment: dict[str, str], ancestors: list[str], refused: bool
) -> None:
    assert (assistant_reason(environment, iter(ancestors)) is not None) is refused


def in_terminal(folder: Path, keys: str, **environment: str) -> tuple[int, str, bool]:
    """Run the real command on a terminal of its own: code, output, and if it was restored."""
    main, side = pty.openpty()
    before = termios.tcgetattr(side)
    process = subprocess.Popen(  # noqa: S603
        ["setsid", "--ctty", *COMMAND, str(folder)],  # noqa: S607 - so that Ctrl+C reaches it
        cwd=ROOT,
        env={**os.environ, **environment},
        stdin=side,
        stdout=side,
        stderr=side,
    )
    output, waiting = b"", list(keys)
    deadline = time.monotonic() + 30
    try:
        while time.monotonic() < deadline:
            if select.select([main], [], [], 0.2)[0]:
                output += os.read(main, 65536)
            elif process.poll() is not None:
                break
            elif waiting and b"q = sair" in output:
                key = waiting.pop(0)
                if key == "T":
                    process.send_signal(signal.SIGTERM)
                else:
                    os.write(main, key.encode())
        code = process.wait(timeout=1)
        return code, output.decode(), termios.tcgetattr(side) == before
    finally:
        process.kill()
        process.wait()
        os.close(main)
        os.close(side)


def test_the_command_saves_and_leaves_no_text_in_the_terminal(folder: Path) -> None:
    code, output, restored = in_terminal(folder, "snq")
    assert (code, restored) == (0, True)
    start, end = output.index("\x1b[?1049h"), output.index("\x1b[?1049l")
    assert SECRET in output[start:end]
    assert SECRET not in output[:start] + output[end:]
    assert output[end:].endswith("Faltam 255 de 257. As respostas estão salvas.\r\n")
    # The screen is clean before each item, and before it is closed.
    assert output.count("\x1b[2J\x1b[H[") == 3
    assert output[:end].endswith("\x1b[2J\x1b[H")
    assert [given.answer for given in read_answers(folder).values()] == ["s", "n"]
    assert stat.S_IMODE((folder / ANSWERS).stat().st_mode) == 0o600


@pytest.mark.parametrize(("ending", "expected"), [("\x03", 0), ("T", 1)])
def test_an_interruption_restores_the_terminal(folder: Path, ending: str, expected: int) -> None:
    code, output, restored = in_terminal(folder, f"s{ending}")
    assert (code, restored) == (expected, True)
    assert SECRET not in output[output.index("\x1b[?1049l") :]
    assert len(read_answers(folder)) == 1


def test_real_texts_are_not_shown_to_an_assistant(folder: Path) -> None:
    items = read_private(folder / QUEUE, Queue).items
    write_private(folder / QUEUE, Queue(fictional=False, items=items))
    code, output, _ = in_terminal(folder, "", CLAUDECODE="1")
    assert code == 1
    assert "use um terminal separado" in output
    assert SECRET not in output
    assert "\x1b[?1049h" not in output


def test_the_output_must_be_a_terminal(folder: Path) -> None:
    done = subprocess.run(  # noqa: S603
        [*COMMAND, str(folder)],
        cwd=ROOT,
        input=b"s",
        capture_output=True,
        check=False,
    )
    assert done.returncode == 1
    assert done.stdout == b""
    assert "precisam ser um terminal" in done.stderr.decode()


# --- Sums -----------------------------------------------------------------------------------


def test_the_sums_checked_by_hand() -> None:
    answers: list[list[Answer]] = [
        ["s", "n", "s", "n", "n"],  # 1st: 1, two useful
        ["n", "?", "s", "n", "n"],  # 1st: 1/3, or 1/2 with the doubt
        ["n", "n", "n", "n", "?"],  # none, or 1/5 with the doubt
        [],  # the search found nothing
    ]
    found = score(answers, "s")
    assert (found.questions, found.hits) == (4, 2)
    assert found.mrr == pytest.approx((1 + 1 / 3) / 4)
    assert found.precision == pytest.approx(3 / 20)
    with_doubts = score(answers, "s?")
    assert with_doubts.hits == 3
    assert with_doubts.mrr == pytest.approx((1 + 1 / 2 + 1 / 5) / 4)
    assert with_doubts.precision == pytest.approx(5 / 20)
    assert first_useful([], "s?") is None


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [(0, 0, 1), (3, 3, 1), (5, 0, 2 / 32), (6, 0, 2 / 64), (1, 8, 2 * 10 / 512)],
)
def test_mcnemar_checked_by_hand(first: int, second: int, expected: float) -> None:
    assert mcnemar(first, second) == mcnemar(second, first) == pytest.approx(expected)


def results(semantic_hits: int, text_hits: int) -> Results:
    def answers(hit: bool) -> list[Answer]:
        return ["n", "s", "n", "n", "n"] if hit else ["n", "n", "?", "n", "n"]

    return Results.model_validate(
        {
            "date": "30/12/2026",
            "commit": "0123456789ab",
            "reviews": 300,
            "items": 237,
            "repeated": 20,
            "repeated_equal": 18,
            "repeated_equal_for_criterion": 19,
            "questions": [
                {
                    "restaurant": q.restaurant,
                    "number": q.number,
                    "text": q.text,
                    "answers": {
                        "semantic": answers(position < semantic_hits),
                        "text": answers(position < text_hits) if position != 29 else [],
                    },
                }
                for position, q in enumerate(QUESTIONS)
            ],
        }
    )


def test_the_report_tells_the_criterion_and_the_difference() -> None:
    fulfilled = render(results(24, 20))
    assert "**24 de 30** perguntas. O critério era 24: **cumprido**." in fulfilled
    assert "| MesaIQ | 24 de 30 (80,0%) | 62,7% a 90,5% | 0,40 | 16,0% |" in fulfilled
    assert "| MesaIQ | 30 de 30 (100,0%) |" in fulfilled  # with the doubts
    assert "| 20 | 4 | 0 | 6 |" in fulfilled
    assert "não permite dizer que uma busca acerta mais" in fulfilled
    assert "p = 0,125" in fulfilled
    assert "nenhum resultado |" in fulfilled
    failed = render(results(23, 10))
    assert "**23 de 30** perguntas. O critério era 24: **não cumprido**." in failed
    assert "a busca do MesaIQ acertou mais" in failed
    assert "p < 0,001" in failed


def test_the_answers_go_back_to_the_search_and_the_position(folder: Path) -> None:
    # Useful only for the review that MesaIQ puts first and the words put second.
    answer_all(folder, lambda item: "s" if item.text.endswith("4") else "n")
    found = calculate(folder)
    assert [q.text for q in found.questions] == [q.text for q in QUESTIONS]
    for position, question in enumerate(found.questions):
        assert question.answers["semantic"] == ["s", "n", "n", "n", "n"]
        expected = [] if position == 7 else ["n", "s", "n", "n", "n"]
        assert question.answers["text"] == expected
    assert (found.items, found.repeated, found.repeated_equal) == (237, 20, 20)


def test_the_first_answer_counts_when_an_item_is_shown_again(folder: Path) -> None:
    repeats = read_private(folder / ORIGIN, Origin).repeats
    doubt = min(repeats)
    answer_all(folder, lambda item: "?" if item.id == doubt else "s" if item.id in repeats else "n")
    found = calculate(folder)
    assert (found.repeated_equal, found.repeated_equal_for_criterion) == (0, 1)
    assert {a for q in found.questions for m in q.answers.values() for a in m} == {"n"}


def calculate(folder: Path) -> Results:
    queue, origin = read_private(folder / QUEUE, Queue), read_private(folder / ORIGIN, Origin)
    return collect(queue, origin, read_answers(folder))


def test_a_missing_answer_or_a_changed_text_stops_the_sums(folder: Path) -> None:
    with pytest.raises(SourceError, match="faltam 257 respostas"):
        calculate(folder)
    answer_all(folder, lambda _: "s")
    given = read_answers(folder)
    last = given.pop(257)
    write_private(folder / ANSWERS, Answers(given=given))
    with pytest.raises(SourceError, match="faltam 1 respostas"):
        calculate(folder)
    other = last.model_copy(update={"shown": "outro"})
    write_private(folder / ANSWERS, Answers(given={**given, 257: other}))
    with pytest.raises(SourceError, match="texto que mudou"):
        calculate(folder)

    items = read_private(folder / QUEUE, Queue).items
    changed = [items[0].model_copy(update={"text": items[0].text + "!"}), *items[1:]]
    write_private(folder / QUEUE, Queue(fictional=True, items=changed))
    with pytest.raises(SourceError, match="não são os mesmos"):
        calculate(folder)


def test_the_score_shows_no_text_and_a_rehearsal_stays_out_of_the_repository(
    folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    answer_all(folder, lambda item: "s" if item.id % 3 else "?")
    published = folder.parent / "publicado"
    published.mkdir()
    monkeypatch.setattr(quality_score, "RESULTS_PATH", published / "quality_results.json")
    monkeypatch.setattr(quality_score, "REPORT_PATH", published / "QUALITY_REPORT.md")
    quality_score.run(folder)
    assert list(published.iterdir()) == []
    assert "ENSAIO" in (folder / "QUALITY_REPORT.md").read_text(encoding="utf-8")

    for name, kind in ((QUEUE, Queue), (ORIGIN, Origin)):
        record = read_private(folder / name, kind)
        write_private(folder / name, record.model_copy(update={"fictional": False}))
    quality_score.run(folder)
    written = "".join(path.read_text(encoding="utf-8") for path in published.iterdir())
    assert len(list(published.iterdir())) == 2
    shown = capsys.readouterr()
    for private in (SECRET, "c004", *read_private(folder / ORIGIN, Origin).fingerprints.values()):
        assert private not in written + shown.out + shown.err


# --- Guard ----------------------------------------------------------------------------------


def test_the_guard_accepts_the_results_and_refuses_a_text(tmp_path: Path) -> None:
    path = tmp_path / "evals/real/quality_results.json"
    path.parent.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # noqa: S603, S607
    fine = results(24, 20).model_dump(mode="json")
    path.write_text(json.dumps(fine))
    assert leaks(tmp_path) == []

    def changed(**changes: object) -> dict[str, object]:
        return {**fine, **changes}

    first, *others = fine["questions"]
    for wrong in (
        changed(note=SECRET),
        changed(date=SECRET),
        changed(commit=SECRET),
        changed(questions=[{**first, "text": SECRET}, *others]),
        changed(questions=[{**first, "review": SECRET}, *others]),
        changed(questions=[{**first, "answers": {**first["answers"], "text": [SECRET]}}, *others]),
        changed(questions=[{**first, "answers": {**first["answers"], SECRET: []}}, *others]),
        changed(questions=others),
    ):
        path.write_text(json.dumps(wrong))
        assert leaks(tmp_path) == ["evals/real/quality_results.json: não tem só tempos e contagens"]
    path.unlink()
    for name in (QUEUE, ORIGIN, ANSWERS):
        (path.parent / name).write_text("{}")
    assert len(leaks(tmp_path)) == 3


def test_the_published_report_is_the_one_of_the_stored_answers() -> None:
    assert RESULTS_PATH.exists() == REPORT_PATH.exists()
    if RESULTS_PATH.exists():
        stored = Results.model_validate_json(RESULTS_PATH.read_bytes())
        assert REPORT_PATH.read_text(encoding="utf-8") == render(stored)
