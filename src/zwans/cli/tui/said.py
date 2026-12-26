"""What Zwans prints while the interface has the screen.

The commands (commands.py), and anything else that writes to the terminal, print with typer.
While the interface is up their output goes to `Said` instead, which hands it on as text, so
it's shown in the conversation and nothing lands on top of what's drawn.
"""

import io
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from zwans.cli.tui.text import Span, clean

SGR = re.compile(r"\x1b\[([0-9;]*)m")
COLOURS = {
    30: "", 31: "class:bad", 32: "class:ok", 33: "class:warn", 34: "class:accent",
    35: "class:accent", 36: "class:accent", 90: "class:quiet",
}  # fmt: skip


class Printed(io.TextIOBase):
    """A stand-in for the terminal that passes on what's written to it. It says it's a
    terminal, so what prints keeps its colours, which `spans` reads."""

    encoding = "utf-8"

    def __init__(self, take: Callable[[str], None]) -> None:
        self._take = take

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return True

    def write(self, text: str) -> int:
        if not isinstance(text, str):  # click tries bytes, to learn what kind of stream it is
            raise TypeError("only text can be written here")
        if text:
            self._take(text)
        return len(text)


@contextmanager
def capturing(take: Callable[[str], None]) -> Iterator[None]:
    """Send everything printed to `take`. prompt_toolkit writes to the terminal it was given
    before this, so the interface itself isn't caught."""
    out, err = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = Printed(take)
    try:
        yield
    finally:
        sys.stdout, sys.stderr = out, err


def spans(printed: str) -> list[list[Span]]:
    """Printed text as rows of spans, its colours as the theme's."""
    rows: list[list[Span]] = [[]]
    colour, strong, dim = "", False, False
    at = 0
    pieces: list[tuple[str, str]] = []
    for found in [*SGR.finditer(printed), None]:
        text = printed[at : found.start() if found else len(printed)]
        if text:
            names = [colour or ("class:quiet" if dim else ""), "class:strong" if strong else ""]
            pieces.append((" ".join(name for name in names if name), clean(text)))
        if found is None:
            break
        at = found.end()
        for code in (int(part or 0) for part in found[1].split(";")):
            if code == 0:
                colour, strong, dim = "", False, False
            elif code == 1:
                strong = True
            elif code == 2:
                dim = True
            elif code in COLOURS:
                colour = COLOURS[code]
    for style, text in pieces:
        first, *others = text.split("\n")
        if first:
            rows[-1].append((style, first))
        for line in others:
            rows.append([(style, line)] if line else [])
    while rows and not rows[-1]:
        rows.pop()
    while rows and not rows[0]:
        rows.pop(0)
    return rows
