"""Search quality with real reviews: queue, labeling and sums. Every text here is invented."""

import json
import os
import pty
import random
import re
import select
import signal
import stat
import subprocess
import sys
import termios
import time
from collections.abc import Callable, Mapping, Sequence
from itertools import pairwise
from pathlib import Path

import pytest
from evals.real import quality_files, quality_score
from evals.real.guard import leaks
from evals.real.quality_files import (
    ANSWERS,
    EARLIER,
    ORIGIN,
    QUEUE,
    RESULTS_PATH,
    Answer,
    Answers,
    Found,
    Given,
    Origin,
    Queue,
    QueueItem,
    Results,
    Unread,
    keep_earlier_answers,
    read_answers,
    read_earlier_answers,
    read_private,
    read_questions,
    run_quietly,
    write_private,
)
from evals.real.quality_label import UNREAD_PAGE, assistant_reason, clean, label, pages, wrap
from evals.real.quality_reading import Reading
from evals.real.quality_score import (
    REPORT_PATH,
    collect,
    is_hit,
    is_unfinished,
    mcnemar,
    reciprocal_rank,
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
from evals.search.records import METHODS, Method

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
    screens = pages(item, "[resposta 12 de no máximo 100]", None, SCREEN)
    assert len(screens) > 1
    for screen in screens:
        assert screen.startswith("[resposta 12 de no máximo 100]")
        assert "Pergunta inventada?" in screen
        assert screen.count("\n") < SCREEN.lines - 1
    assert re.findall(r"palavra\d+", "\n".join(screens)) == words
    # The notice does not move the text to other pages, and still fits.
    warned = pages(item, "[resposta 12 de no máximo 100]", None, SCREEN, UNREAD_PAGE)
    assert [screen.replace(UNREAD_PAGE, "") for screen in warned] == screens
    assert all(screen.count("\n") < SCREEN.lines - 1 for screen in warned)


# --- Keys -----------------------------------------------------------------------------------


def found_in(*lists: tuple[Sequence[int], Sequence[int]]) -> list[Found]:
    """For each question, the items that MesaIQ and the words found, best first."""
    return [
        Found(question=question, method=method, rank=rank, item=item)
        for question, both in enumerate(lists)
        for method, items in zip(METHODS, both, strict=True)
        for rank, item in enumerate(items, start=1)
    ]


class Person:
    """Answers through the same loop as the terminal, and keeps what was shown and saved."""

    def __init__(self, found: Sequence[Found], earlier: Mapping[int, Answer] | None = None):
        self.reading = Reading(found)
        self.items = {
            number: QueueItem(id=number, question="P?", text=f"texto {number}")
            for number in {result.item for result in found}
        }
        self.earlier = {number: self.given(number, a) for number, a in (earlier or {}).items()}
        self.saved = dict(self.earlier)
        self.saves = 0
        self.screens: list[str] = []

    def given(self, number: int, answer: Answer) -> Given:
        return Given(shown=self.items[number].fingerprint(), answer=answer)

    def _label(self, key: Callable[[], str]) -> None:
        def save(answers: Mapping[int, Given]) -> None:
            self.saved = dict(answers)
            self.saves += 1

        left = label(
            self.items,
            self.reading,
            self.saved,
            self.earlier,
            save,
            key,
            self.screens.append,
            lambda: SCREEN,
        )
        assert left == self.saved

    def press(self, keys: str) -> None:
        """Fails if a key is left over, because the labeling ended before it."""
        pressed = iter(keys)
        self._label(lambda: next(pressed))
        assert next(pressed, None) is None

    def answer(self, truth: Mapping[int, Answer]) -> list[int]:
        """Answer what is asked until the end. Return the items, in order."""
        asked: list[int] = []

        def key() -> str:
            asked.append(self.shown())
            return truth[asked[-1]]

        self._label(key)
        return asked

    def shown(self, screen: int = -1) -> int:
        match = re.search(r"^texto (\d+)", self.screens[screen], re.MULTILINE)
        assert match
        return int(match[1])

    def answers(self) -> dict[int, str]:
        return {number: given.answer for number, given in self.saved.items()}


# --- What has to be read --------------------------------------------------------------------


def test_each_list_stops_at_the_first_useful_and_goes_by_rounds() -> None:
    person = Person(found_in(([1, 2, 3], [4, 5, 6]), ([7, 8, 9], [])))
    asked = person.answer({1: "s", 4: "n", 5: "n", 6: "n", 7: "n", 8: "s"})
    assert set(asked[:3]) == {1, 4, 7}
    assert set(asked[3:5]) == {5, 8}
    assert asked[5:] == [6]  # 2, 3 and 9 were not needed


def test_an_item_of_both_searches_is_shown_once_and_counts_for_both() -> None:
    person = Person(found_in(([1, 2, 3], [4, 1, 5])))
    # 4 comes before 1 or is not needed: the useful one closes both lists.
    assert person.answer({1: "s", 4: "n"}) in ([1], [4, 1])
    person = Person(found_in(([1, 2], [1, 3])))
    assert person.answer({1: "n", 2: "n", 3: "s"})[0] == 1
    assert sorted(person.saved) == [1, 2, 3]


def test_earlier_answers_are_reused_even_a_useful_one_further_down() -> None:
    # 3 is useful in the third position: the first list is never read.
    person = Person(found_in(([1, 2, 3], [4, 5])), earlier={3: "s", 4: "n"})
    assert person.answer({5: "n"}) == [5]
    assert person.screens[0].startswith("[resposta 1 de no máximo 100]")


def test_a_doubt_goes_on_reading() -> None:
    assert Person(found_in(([1, 2, 3], []))).answer({1: "?", 2: "s"}) == [1, 2]


def test_a_search_without_results_has_nothing_to_read() -> None:
    person = Person(found_in(([], []), ([1], [])))
    assert person.answer({1: "n"}) == [1]
    assert Person([]).answer({}) == []


def wide(questions: int) -> list[Found]:
    """Ten different items in each question."""
    return found_in(
        *(
            (list(range(start, start + 5)), list(range(start + 5, start + 10)))
            for start in range(1, questions * 10, 10)
        )
    )


def test_it_ends_at_100_new_answers_across_sessions() -> None:
    nothing: dict[int, Answer] = dict.fromkeys(range(1, 301), "n")
    person = Person(wide(30), earlier={2: "n", 300: "?"})
    person.press("n" * 60 + "q")
    assert person.screens[-1].startswith("[resposta 61 de no máximo 100]")
    asked = person.answer(nothing)
    assert len(asked) == 40
    assert person.screens[-1].startswith("[resposta 100 de no máximo 100]")
    assert len(person.saved) == 102
    assert person.answer(nothing) == []  # and no more in another session


def test_the_order_does_not_depend_on_leaving_and_coming_back() -> None:
    truth: dict[int, Answer] = {n: "s" if n % 7 == 0 else "n" for n in range(1, 101)}
    at_once = Person(wide(10)).answer(truth)
    person = Person(wide(10))
    asked: list[int] = []
    while (following := person.reading.next_item(person.saved)) is not None:
        keys = iter([truth[following], "q"])
        person._label(keys.__next__)
        asked.append(following)
    assert asked == at_once


@pytest.mark.parametrize("seed", range(200))
def test_the_hits_are_the_ones_of_reading_everything(seed: int) -> None:
    """Brute force: random lists, with items in both searches, and random earlier answers."""
    chooser = random.Random(seed)  # noqa: S311
    lists = []
    for question in range(9):
        pool = range(question * 10 + 1, question * 10 + chooser.randint(5, 10) + 1)
        sizes = chooser.randint(1, 5), chooser.randint(0, 5)
        lists.append(tuple(chooser.sample(pool, size) for size in sizes))
    found = found_in(*((first, second) for first, second in lists))
    everything = sorted({result.item for result in found})
    kinds: list[Answer] = ["s", "n", "?"]
    weights = chooser.choice([(1, 8, 1), (3, 5, 2), (1, 1, 1)])
    truth = dict(zip(everything, chooser.choices(kinds, weights, k=len(everything)), strict=True))
    earlier = chooser.sample(everything, chooser.randint(0, 11))
    person = Person(found, {item: truth[item] for item in earlier})
    asked = person.answer(truth)

    assert len(asked) == len(set(asked)) < 100
    assert not set(asked) & set(earlier)
    known = person.answers()
    for both in lists:
        for items in both:
            whole = [truth[item] for item in items]
            read: list[Answer | Unread] = [truth[i] if i in known else "-" for i in items]
            for useful in ("s", "s?"):
                assert is_hit(read, useful) == any(answer in useful for answer in whole)
                rank = reciprocal_rank(read, useful)
                first = next((1 / n for n, a in enumerate(whole, 1) if a in useful), 0)
                assert rank is None or rank == first
    # Nothing was asked in vain: each one was the next of a list without a useful one.
    answered = set(earlier)
    for item in asked:
        assert any(
            item in items
            and not any(truth[i] == "s" for i in items if i in answered)
            and answered.issuperset(items[: items.index(item)])
            for both in lists
            for items in both
        )
        answered.add(item)


# --- Corrections and pages ------------------------------------------------------------------


def test_a_correction_finds_again_what_is_left_to_read() -> None:
    person = Person(found_in(([1, 2, 3], []), ([4, 5], [])))
    person.press("snq")
    first, second = person.shown(0), person.shown(1)
    assert {first, second} == {1, 4}
    # In another session nothing can be corrected: v stays in the same item.
    person.press("vq")
    assert person.shown() == person.shown(-2)

    person = Person(found_in(([1, 2, 3], []), ([4, 5], [])))
    keys = iter("sn" + "vvn" + "q")
    person._label(lambda: next(keys))
    assert person.answers() == {first: "n", second: "n"}
    shown = [person.shown(n) for n in range(len(person.screens))]
    assert shown[:2] == [first, second]
    assert shown[3:5] == [second, first]
    assert "resposta atual: s" in person.screens[4]
    titles = [screen.split("\n")[0] for screen in person.screens]
    assert titles == [f"[resposta {n} de no máximo 100]" for n in (1, 2, 3, 2, 1, 3)]
    assert shown[5] in (2, 5)  # both lists are open again


def test_a_correction_to_useful_closes_the_list_and_loses_nothing() -> None:
    person = Person(found_in(([1, 2, 3], [])))
    keys = iter("nnvvs")
    person._label(lambda: next(keys))
    assert person.answers() == {1: "s", 2: "n"}  # the answer that is no longer needed stays
    assert next(keys, None) is None  # it ended by itself


def test_other_keys_do_nothing() -> None:
    person = Person(found_in(([1, 2], [])))
    person.press("x1\x1b[A\nvq")
    assert person.saves == 0


def test_a_long_text_has_to_be_seen_until_the_end() -> None:
    person = Person(found_in(([1, 2], [])))
    person.items[1] = QueueItem(id=1, question="P?", text="texto 1 " + "palavra " * 400)
    count = len(pages(person.items[1], "[x]", None, SCREEN))
    person.press("s" + "n" + " " + "?" + "q")
    assert person.saves == 0
    warned = [UNREAD_PAGE in screen for screen in person.screens]
    assert warned == [False, True, True, False, True]
    person.press(" " * (count - 1) + "nq")
    assert person.answers() == {1: "n"}
    assert UNREAD_PAGE not in person.screens[-1]


def test_the_screen_has_no_hint() -> None:
    """The same item looks the same in any search, position or round."""
    first = Person(found_in(([1, 2, 3], [])), earlier={})
    first.press("q")
    last = Person(found_in(([], [7, 8, 9, 6, 1])), earlier={7: "n", 8: "n", 9: "n", 6: "?"})
    last.press("q")
    assert first.screens == last.screens
    for hint in ("semantic", "MesaIQ", "palavras", "posição", "rodada", "Restaurante", "1ª"):
        assert hint not in first.screens[0]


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
    assert output[end:].endswith(
        "Ainda não terminou: repita o comando para continuar. "
        "2 respostas novas, de no máximo 100. Todas estão salvas.\r\n"
    )
    # The screen is clean before each item, and before it is closed.
    assert output.count("\x1b[2J\x1b[H[resposta ") == 3
    assert output[:end].endswith("\x1b[2J\x1b[H")
    assert [given.answer for given in read_answers(folder).values()] == ["s", "n"]
    assert stat.S_IMODE((folder / ANSWERS).stat().st_mode) == 0o600


def test_the_earlier_answers_are_copied_once_and_do_not_count(folder: Path) -> None:
    items = read_private(folder / QUEUE, Queue).items[:11]
    old = {item.id: Given(shown=item.fingerprint(), answer="n") for item in items}
    write_private(folder / ANSWERS, Answers(given=old))
    content, queue = (folder / ANSWERS).read_bytes(), (folder / QUEUE).read_bytes()
    assert "[resposta 1 de no máximo 100]" in in_terminal(folder, "nq")[1]
    assert "[resposta 2 de no máximo 100]" in in_terminal(folder, "nq")[1]
    assert (folder / EARLIER).read_bytes() == content
    assert stat.S_IMODE((folder / EARLIER).stat().st_mode) == 0o600
    assert (folder / QUEUE).read_bytes() == queue
    given = read_answers(folder)
    assert len(given) == 13
    assert {item: given[item] for item in old} == old
    # An earlier answer that disappears stops everything.
    write_private(folder / ANSWERS, Answers(given={12: given[max(given)]}))
    with pytest.raises(SourceError, match="sumiu ou mudou"):
        read_earlier_answers(folder, read_answers(folder))


def test_the_command_ends_by_itself(folder: Path) -> None:
    items = read_private(folder / QUEUE, Queue).items
    given = {item.id: Given(shown=item.fingerprint(), answer="n") for item in items[:-20]}
    reading = Reading(read_private(folder / ORIGIN, Origin).found)
    del given[1]
    assert reading.next_item(given) == 1
    write_private(folder / ANSWERS, Answers(given=given))
    code, output, restored = in_terminal(folder, "s")
    assert (code, restored) == (0, True)
    assert "Terminou: não falta ler nada. 1 respostas novas" in output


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
    answers: list[list[Answer | Unread]] = [
        ["s", "-", "-", "-", "-"],  # 1st: 1
        ["n", "?", "s", "-", "-"],  # 1st: 1/3, or 1/2 with the doubt
        ["n", "n", "n", "n", "?"],  # none, or 1/5 with the doubt
        [],  # the search found nothing
        ["n", "-", "-", "s", "-"],  # a hit in an uncertain position
        ["?", "n", "-", "-", "-"],  # stopped by the limit: a miss, or 1 with the doubt
    ]
    found = score(answers, "s")
    assert (found.questions, found.hits, found.mrr_lists) == (6, 3, 4)
    assert found.mrr == pytest.approx((1 + 1 / 3) / 4)
    with_doubts = score(answers, "s?")
    assert (with_doubts.hits, with_doubts.mrr_lists) == (5, 5)
    assert with_doubts.mrr == pytest.approx((1 + 1 / 2 + 1 / 5 + 0 + 1) / 5)
    assert [is_unfinished(ranking) for ranking in answers] == [False] * 5 + [True]
    assert score([["-"]], "s").mrr is None


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [(0, 0, 1), (3, 3, 1), (5, 0, 2 / 32), (6, 0, 2 / 64), (1, 8, 2 * 10 / 512)],
)
def test_mcnemar_checked_by_hand(first: int, second: int, expected: float) -> None:
    assert mcnemar(first, second) == mcnemar(second, first) == pytest.approx(expected)


def results(semantic_hits: int, text_hits: int) -> Results:
    def answers(hit: bool) -> list[Answer | Unread]:
        return ["n", "s", "-", "-", "-"] if hit else ["n", "n", "?", "n", "n"]

    return Results.model_validate(
        {
            "date": "30/12/2026",
            "commit": "0123456789ab",
            "reviews": 300,
            "items": 237,
            "earlier_answers": 11,
            "new_answers": 88,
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
    assert "| MesaIQ | 24 de 30 (80,0%) | 62,7% a 90,5% | 0,40 | 30 de 30 |" in fulfilled
    assert "| MesaIQ | 30 de 30 (100,0%) |" in fulfilled  # with the doubts
    assert "| 20 | 4 | 0 | 6 |" in fulfilled
    assert "não permite dizer que uma busca acerta mais" in fulfilled
    assert "p = 0,125" in fulfilled
    assert "nenhum resultado |" in fulfilled
    failed = render(results(23, 10))
    assert "**23 de 30** perguntas. O critério era 24: **não cumprido**." in failed
    assert "a busca do MesaIQ acertou mais" in failed
    assert "p < 0,001" in failed


def test_the_report_says_when_the_limit_stopped_the_reading() -> None:
    fine = results(24, 20)
    assert "não interrompeu nenhuma lista" in render(fine)
    assert "11 de antes da mudança e 88 novas" in render(fine)
    assert "Esta não era a regra original" in render(fine)
    assert "| não · útil · não lida · não lida · não lida |" in render(fine)
    last = fine.questions[-1]
    cut = last.model_copy(update={"answers": {"semantic": ["n", "-", "-"], "text": []}})
    stopped = render(fine.model_copy(update={"questions": [*fine.questions[:-1], cut]}))
    assert "1 listas do MesaIQ e 0 da busca por palavras" in stopped
    assert "**24 de 30**" in stopped


def read_all(folder: Path, choose: Callable[[QueueItem], Answer], limit: int = 1000) -> int:
    """Answer in the order of the reading, as the terminal does. Return how many."""
    keep_earlier_answers(folder)
    items = {item.id: item for item in read_private(folder / QUEUE, Queue).items}
    reading = Reading(read_private(folder / ORIGIN, Origin).found)
    given = read_answers(folder)
    done = 0
    while done < limit and (number := reading.next_item(given)) is not None:
        item = items[number]
        given[number] = Given(shown=item.fingerprint(), answer=choose(item))
        done += 1
    write_private(folder / ANSWERS, Answers(given=given))
    return done


def calculate(folder: Path) -> Results:
    queue, origin = read_private(folder / QUEUE, Queue), read_private(folder / ORIGIN, Origin)
    given = read_answers(folder)
    return collect(queue, origin, given, read_earlier_answers(folder, given))


def test_the_answers_go_back_to_the_search_and_the_position(folder: Path) -> None:
    # Useful only for the review that MesaIQ puts first and the words put second.
    done = read_all(folder, lambda item: "s" if item.text.endswith("4") else "n")
    found = calculate(folder)
    assert [q.text for q in found.questions] == [q.text for q in QUESTIONS]
    for position, question in enumerate(found.questions):
        assert question.answers["semantic"] == ["s", "-", "-", "-", "-"]
        words = question.answers["text"]
        if position == 7:
            assert words == []
        else:  # the first one is not needed if the useful one was read before it
            assert words[0] in ("n", "-")
            assert words[1:] == ["s", "-", "-", "-"]
    assert (found.items, found.earlier_answers, found.new_answers) == (237, 0, done)
    assert 30 < done < 60


def test_something_to_read_stops_the_sums_unless_the_limit_was_reached(folder: Path) -> None:
    read_all(folder, lambda _: "n", 99)
    with pytest.raises(SourceError, match="ainda há o que ler, com 99 respostas novas"):
        calculate(folder)
    read_all(folder, lambda _: "n", 1)
    found = calculate(folder)
    assert found.new_answers == 100
    assert any(is_unfinished(q.answers["semantic"]) for q in found.questions)
    assert "O limite de 100 respostas novas chegou antes do fim" in render(found)


def test_a_changed_text_stops_the_sums(folder: Path) -> None:
    read_all(folder, lambda _: "s")
    calculate(folder)
    given = read_answers(folder)
    number = next(iter(given))
    other = given[number].model_copy(update={"shown": "outro"})
    write_private(folder / ANSWERS, Answers(given={**given, number: other}))
    with pytest.raises(SourceError, match="texto que mudou"):
        calculate(folder)

    write_private(folder / ANSWERS, Answers(given=given))
    items = read_private(folder / QUEUE, Queue).items
    changed = [items[0].model_copy(update={"text": items[0].text + "!"}), *items[1:]]
    write_private(folder / QUEUE, Queue(fictional=True, items=changed))
    with pytest.raises(SourceError, match="não são os mesmos"):
        calculate(folder)


def test_the_score_shows_no_text_and_a_rehearsal_stays_out_of_the_repository(
    folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    read_all(folder, lambda item: "s" if item.id % 3 else "?")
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
        changed(new_answers=SECRET),
        changed(new_answers=101),
    ):
        path.write_text(json.dumps(wrong))
        assert leaks(tmp_path) == ["evals/real/quality_results.json: não tem só tempos e contagens"]
    path.unlink()
    for name in (QUEUE, ORIGIN, ANSWERS, EARLIER):
        (path.parent / name).write_text("{}")
    assert len(leaks(tmp_path)) == 4


def test_the_published_report_is_the_one_of_the_stored_answers() -> None:
    assert RESULTS_PATH.exists() == REPORT_PATH.exists()
    if RESULTS_PATH.exists():
        stored = Results.model_validate_json(RESULTS_PATH.read_bytes())
        assert REPORT_PATH.read_text(encoding="utf-8") == render(stored)
