"""Label the queue in the terminal, one key per answer.

    uv run python -m evals.real.quality_label

It shows real texts, so it refuses to run inside Claude Code or the terminal of VS Code. Every
answer is saved at once. Run the same command to continue.
"""

import argparse
import os
import re
import shutil
import signal
import sys
import termios
import tty
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from evals.real.quality_files import (
    ANSWERS,
    FOLDER,
    QUEUE,
    Answer,
    Answers,
    Given,
    Queue,
    QueueItem,
    open_folder,
    read_answers,
    read_private,
    run_quietly,
    write_private,
)
from evals.real.source import SourceError

RULE = (
    "Útil = ajuda a responder à pergunta, com opinião boa ou ruim. Só falar do assunto não basta."
)
KEYS = "s = útil | n = não útil | ? = dúvida | v = voltar | q = sair"
MORE = "espaço = próxima página"
MAX_WIDTH = 100
# The alternate screen has no history, and the text is gone when it is closed.
_ENTER, _LEAVE, _CLEAR = "\x1b[?1049h", "\x1b[?1049l", "\x1b[2J\x1b[H"

# Whole sequences first, so that their parameters do not stay as text.
_SEQUENCES = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"  # CSI: colors, cursor, clear
    r"|(?:\x1b[\]PX^_]|[\x9d\x90\x98\x9e\x9f])[^\x07\x1b\x9c\n]*(?:\x07|\x1b\\|\x9c)"  # OSC, DCS
    r"|\x1b[ -/]*[0-~]"
)


# --- Text -----------------------------------------------------------------------------------


def clean(text: str) -> str:
    """Only what can be read: the text is from someone else and could command the terminal."""
    text = _SEQUENCES.sub("", text)
    text = re.sub(r"\r\n?|[\u2028\u2029\x85\v\f]", "\n", text).replace("\t", " ")
    # Cc: controls; Cf: invisible, such as the ones that reverse the direction; Cs: not text.
    return "".join(
        c for c in text if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf", "Cs")
    )


def _columns(text: str) -> int:
    return sum(
        0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1
        for c in text
    )


def wrap(text: str, width: int) -> list[str]:
    """Break the lines between words, and a word only if it does not fit in one line."""
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            if line and _columns(line) + 1 + _columns(word) <= width:
                line += f" {word}"
                continue
            if line:
                lines.append(line)
            line = ""
            for character in word:
                if _columns(line + character) > width:
                    lines.append(line)
                    line = ""
                line += character
        lines.append(line)
    return lines


def pages(
    item: QueueItem, position: int, total: int, current: str | None, size: os.terminal_size
) -> list[str]:
    """The screens of one item. Most texts fit in one."""
    width = max(min(size.columns - 1, MAX_WIDTH), 20)
    head = [
        f"[{position + 1} de {total}]",
        "",
        *wrap(f"Pergunta: {clean(item.question)}", width),
        *wrap(RULE, width),
        "",
        "Avaliação:",
    ]
    answered = f"\nresposta atual: {current}" if current else ""
    foot = ["", *wrap(KEYS + answered, width)]
    body = wrap(clean(item.text), width)
    # One line for the number of the page, and the last one of the screen stays free.
    room = max(size.lines - len(head) - len(foot) - 2, 1)
    parts = [body[start : start + room] for start in range(0, len(body), room)]
    if len(parts) == 1:
        return ["\n".join([*head, *body, *foot])]
    return [
        "\n".join([*head, *part, f"-- página {number} de {len(parts)}; {MORE} --", *foot])
        for number, part in enumerate(parts, start=1)
    ]


# --- Questions and answers ------------------------------------------------------------------


def label(
    items: Sequence[QueueItem],
    given: Mapping[int, Given],
    save: Callable[[Mapping[int, Given]], None],
    key: Callable[[], str],
    show: Callable[[str], None],
    size: Callable[[], os.terminal_size] = shutil.get_terminal_size,
) -> int:
    """Ask about the items without an answer, in order. Return how many remain."""
    answers = dict(given)

    def next_unanswered(start: int) -> int:
        order = [*range(start, len(items)), *range(start)]
        return next((i for i in order if items[i].id not in answers), len(items))

    position, page = next_unanswered(0), 0
    seen_all = False
    while True:
        if position == len(items):
            show("Todos os itens têm resposta.\n\nv = voltar ao último | q = sair")
            screens = [""]
        else:
            item = items[position]
            current = answers[item.id].answer if item.id in answers else None
            screens = pages(item, position, len(items), current, size())
            page %= len(screens)
            seen_all = seen_all or page == len(screens) - 1
            show(screens[page])
        pressed = key().lower()
        if pressed == "q":
            break
        if pressed == "v":
            position, page, seen_all = max(position - 1, 0), 0, False
        elif position == len(items):
            continue
        elif pressed == " ":
            page += 1
        # A text of more than one page has to be seen until the end.
        elif pressed in ("s", "n", "?") and seen_all:
            answers[item.id] = Given(shown=item.fingerprint(), answer=cast(Answer, pressed))
            save(answers)
            position, page, seen_all = next_unanswered(position), 0, False
    return sum(item.id not in answers for item in items)


# --- Terminal -------------------------------------------------------------------------------


def _ancestors() -> Iterator[str]:
    """Names of the programs that started this one."""
    process = os.getppid()
    while process > 1:
        try:
            name, rest = Path(f"/proc/{process}/stat").read_text().split("(", 1)[1].rsplit(")", 1)
        except (OSError, IndexError):
            return
        yield name
        process = int(rest.split()[1])


def assistant_reason(environment: Mapping[str, str], ancestors: Iterator[str]) -> str | None:
    """Why the screen could be read by an assistant, if there is a sign of it."""
    names = {name.lower() for name in ancestors}
    if any(name.startswith("CLAUDE") for name in environment) or "AI_AGENT" in environment:
        return "o comando está dentro do Claude Code"
    if any(name.startswith("claude") for name in names):
        return "o comando foi iniciado pelo Claude Code"
    if environment.get("TERM_PROGRAM") == "vscode" or names & {"code", "code-insiders", "codium"}:
        return "o comando está no terminal do VS Code"
    return None


@contextmanager
def private_screen() -> Iterator[None]:
    """One key at a time, on a screen without history. The terminal is always restored."""
    descriptor = sys.stdin.fileno()
    before = termios.tcgetattr(descriptor)
    # A suspended program would leave the text on the screen.
    suspend = signal.signal(signal.SIGTSTP, signal.SIG_IGN)
    try:
        tty.setcbreak(descriptor)
        sys.stdout.write(_ENTER + _CLEAR)
        sys.stdout.flush()
        yield
    finally:
        sys.stdout.write(_CLEAR + _LEAVE)
        sys.stdout.flush()
        termios.tcsetattr(descriptor, termios.TCSAFLUSH, before)
        signal.signal(signal.SIGTSTP, suspend)


def _show(screen: str) -> None:
    sys.stdout.write(_CLEAR + screen)
    sys.stdout.flush()


def _key() -> str:
    # Keys pressed before the item was shown are not an answer to it.
    termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    pressed = os.read(sys.stdin.fileno(), 1)
    return pressed.decode("ascii", "ignore") if pressed else "q"  # empty: terminal closed


def run(folder: Path) -> None:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise SourceError("a entrada e a saída precisam ser um terminal")
    folder = open_folder(folder)
    queue = read_private(folder / QUEUE, Queue)
    reason = assistant_reason(os.environ, _ancestors())
    if reason and not queue.fictional:
        raise SourceError(f"{reason}, e os textos são reais: use um terminal separado")
    given = read_answers(folder)
    shown = {item.id: item.fingerprint() for item in queue.items}
    if any(shown.get(number) != answer.shown for number, answer in given.items()):
        raise SourceError("um item já respondido mudou")

    remaining = len(queue.items) - len(given)
    try:
        with private_screen():
            remaining = label(
                queue.items,
                given,
                lambda answers: write_private(folder / ANSWERS, Answers(given=dict(answers))),
                _key,
                _show,
            )
    except KeyboardInterrupt:
        remaining = len(queue.items) - len(read_answers(folder))
    print(f"Faltam {remaining} de {len(queue.items)}. As respostas estão salvas.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Rotula os resultados das buscas.")
    parser.add_argument("--folder", type=Path, default=FOLDER)
    args = parser.parse_args()
    os.umask(0o077)
    for ending in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(ending, lambda *_: sys.exit(1))
    return run_quietly(lambda: run(args.folder))


if __name__ == "__main__":
    raise SystemExit(main())
