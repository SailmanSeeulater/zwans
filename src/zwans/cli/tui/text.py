"""Text as terminal cells: how wide it is, where it wraps, and which characters may be drawn.

Everything the interface draws goes through here. Text from a model, a command or a file is
cleaned first (`clean`), so nothing in it can act on the terminal, and so every terminal
agrees on how wide it is: a cluster such as a family emoji or a flag takes a different number
of cells in different terminals, and one wrong guess pushes the rest of the row out of line.
Those are drawn as the plain characters they're made of. What's copied is the original text.
"""

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

from prompt_toolkit.layout.screen import Char
from prompt_toolkit.utils import get_cwidth

from zwans.cli.terminal_text import printable

type Span = tuple[str, str]  # a style and the text in it
type Action = Callable[[], None]
type Cell = tuple[str, int, str]  # a character with what combines with it, its width, its style

ELLIPSIS = "…"
TAB = 4
MAX_COMBINING = 4  # marks kept on one character: more only smears over the rows around it

# Characters that take no room or show nothing, and so can hide something: written out.
HIDDEN = re.compile(
    "[\u00ad\u115f\u1160\u180e\u200b\u2028\u2029\u2060-\u2065\u206a-\u206f\u3164\ufeff\uffa0"
    "\ufff9-\ufffc\U000e0000-\U000e0fff]|[\ufe00-\ufe0f]{2,}"
)
MARKS = re.compile("[\u061c\u200e\u200f]")  # direction marks, common in Arabic and Hebrew
EMOJI = "\u2190-\u2bff\U0001f000-\U0001faff"
JOINED = re.compile(f"(?<=[{EMOJI}\ufe0f])\u200d")
SELECTORS = re.compile("[\ufe00-\ufe0f\u20e3]")
SKIN = re.compile(f"(?<=[{EMOJI}])[\U0001f3fb-\U0001f3ff]")
FLAGS = re.compile("[\U0001f1e6-\U0001f1ff]")
SURROGATES = re.compile("[\ud800-\udfff]")


def clean(text: str, exact: bool = False) -> str:
    """`text` with nothing in it that acts on the terminal or upsets its columns. With
    `exact`, for a command or a change the person is asked to allow, direction marks are
    written out too rather than left out."""
    text = printable(text)
    if text.isascii():
        return text
    text = HIDDEN.sub(_escape, text)
    text = MARKS.sub(_escape if exact else "", text)
    text = JOINED.sub("", text)
    text = SKIN.sub("", text)
    text = SELECTORS.sub("", text)
    text = FLAGS.sub(lambda m: chr(ord(m.group()) - 0x1F1E6 + ord("A")), text)
    return SURROGATES.sub("\ufffd", text)


def _escape(match: re.Match[str]) -> str:
    return "".join(
        f"\\u{ord(c):04x}" if ord(c) < 0x10000 else f"\\U{ord(c):08x}" for c in match.group()
    )


def width(text: str) -> int:
    """How many cells `text` takes."""
    return len(text) if text.isascii() else sum(max(0, get_cwidth(c)) for c in text)


def cells(spans: Iterable[Span]) -> list[Cell]:
    """The spans a character at a time, each with the marks that combine with it. Tabs become
    spaces, up to the next stop."""
    out: list[Cell] = []
    column = 0
    for style, text in spans:
        for char in text:
            if char == "\t":
                room = TAB - column % TAB
                out += [(" ", 1, style)] * room
                column += room
                continue
            wide = 1 if " " <= char <= "~" else max(0, get_cwidth(char))
            if wide:
                out.append((char, wide, style))
                column += wide
            elif out and out[-1][0] != " ":
                before, room, was = out[-1]
                if len(before) <= MAX_COMBINING:
                    out[-1] = (before + char, room, was)
            else:  # a mark with nothing to sit on
                out.append(("◌" + char, 1, style))
                column += 1
    return out


def spans_of(row: Iterable[Cell]) -> list[Span]:
    """Cells back as spans, those in the same style joined."""
    out: list[Span] = []
    for char, _, style in row:
        if out and out[-1][0] == style:
            out[-1] = (style, out[-1][1] + char)
        else:
            out.append((style, char))
    return out


def wrap(spans: Iterable[Span], room: int, hang: int = 0) -> list[list[Span]]:
    """The spans as rows at most `room` cells wide, broken between words where it can be, the
    rows after the first moved in by `hang`. Always at least one row."""
    room = max(room, 1)
    hang = hang if hang < room // 2 else 0
    rows: list[list[Cell]] = []
    row: list[Cell] = []
    used = 0
    gap = -1  # where the row could be broken: just after its last space
    for cell in cells(spans):
        if cell[0] == " " and used >= room:
            gap = len(row)  # the row ends with a whole word, and its break takes the space's place
            continue
        if used + cell[1] > room and row:
            cut = gap if gap > (hang if rows else 0) else len(row)
            rest = row[cut:]
            rows.append(_trimmed(row[:cut]))
            row = [(" ", 1, "")] * hang + rest
            used, gap = sum(c[1] for c in row), -1
        row.append(cell)
        used += cell[1]
        if cell[0] == " ":
            gap = len(row)
    rows.append(row)
    return [spans_of(r) for r in rows]


def _trimmed(row: list[Cell]) -> list[Cell]:
    end = len(row)
    while end and row[end - 1][0] == " " and not row[end - 1][2]:
        end -= 1
    return row[:end]


def fold(spans: Iterable[Span], room: int) -> list[list[Span]]:
    """The spans as rows of at most `room` cells with every character kept, for code: a row
    ends after a space or a comma when there's one near its end."""
    row = cells(spans)
    rows: list[list[Span]] = []
    start = used = 0
    for index, cell in enumerate(row):
        if used + cell[1] > room and index > start:
            end = next(
                (at for at in range(index, max(start, index - 24), -1) if row[at - 1][0] in " ,"),
                index,
            )
            rows.append(spans_of(row[start:end]))
            used = sum(part[1] for part in row[end:index])
            start = end
        used += cell[1]
    rows.append(spans_of(row[start:]))
    return rows


def clip(text: str, room: int) -> str:
    """`text` on one line of at most `room` cells, cut after a word when one ends nearby."""
    text = " ".join(text.split("\n"))
    if width(text) <= room:
        return text
    if room <= 1:
        return ELLIPSIS[:room]
    kept, used = [], 0
    for char, wide, _ in cells([("", text)]):
        if used + wide > room - 1:
            break
        kept.append(char)
        used += wide
    line = "".join(kept)
    words = line.rpartition(" ")[0]
    if words and width(line) - width(words) <= max(10, room // 4):
        line = words
    return line.rstrip() + ELLIPSIS


def clip_start(text: str, room: int) -> str:
    """`text` cut from its start, as a path is so its file's name stays, at a folder when
    there's one to cut at."""
    if width(text) <= room:
        return text
    if room <= 1:
        return ELLIPSIS[:room]
    kept: list[str] = []
    used = 0
    for char, wide, _ in reversed(cells([("", text)])):
        if used + wide > room - 1:
            break
        kept.append(char)
        used += wide
    line = "".join(reversed(kept))
    slash = line.find("/")
    if 0 < slash < len(line) - 1:
        line = line[slash:]
    return ELLIPSIS + line


def length(spans: Iterable[Span]) -> int:
    return sum(width(text) for _, text in spans)


@dataclass(frozen=True)
class Hit:
    """Cells of a line that do something when clicked."""

    start: int
    end: int
    action: Action


@dataclass
class Line:
    """One row of a block: what's written, what the rest of the row is filled with, and what
    clicking it does."""

    spans: list[Span]
    fill: str = ""
    hits: tuple[Hit, ...] = ()
    action: Action | None = None  # for a click anywhere else on it
    _drawn: tuple[tuple[int, int, str], dict[int, Char]] | None = field(default=None, repr=False)

    @property
    def text(self) -> str:
        return "".join(text for _, text in self.spans)

    def draw(self, x: int, room: int, base: str) -> dict[int, Char]:
        """The line's cells, by screen column, starting at `x`: exactly `room` of them, over
        what the pane is styled with."""
        key = (x, room, base)
        if self._drawn is not None and self._drawn[0] == key:
            return self._drawn[1]
        row: dict[int, Char] = {}
        at, end = x, x + room
        for char, wide, style in cells(self.spans):
            if at + wide > end:
                break
            row[at] = char_of(char, f"{base} {style}")
            for covered in range(at + 1, at + wide):
                row[covered] = char_of("", "")
            at += wide
        blank = char_of(" ", f"{base} {self.fill}")
        for column in range(at, end):
            row[column] = blank
        self._drawn = (key, row)
        return row


@lru_cache(maxsize=65536)
def char_of(char: str, style: str) -> Char:
    """prompt_toolkit's cell, one object for each character and style, as it compares them."""
    return Char(char, style)


def sides(left: Sequence[Span], right: Sequence[Span], room: int, gap: int = 2) -> list[Span]:
    """A row with `left` at its start and `right` at its end. `right` gives way first when
    there isn't room for both, then `left` is cut."""
    left, right = list(left), list(right)
    if right and length(left) + gap + length(right) > room:
        right = []
    used = length(left)
    if used > room:
        return cut(left, room)
    if not right:
        return left
    return [*left, ("", " " * (room - used - length(right))), *right]


def cut(spans: Iterable[Span], room: int) -> list[Span]:
    """The spans at most `room` cells wide, ending in an ellipsis when something was cut."""
    row = cells(spans)
    if sum(cell[1] for cell in row) <= room:
        return spans_of(row)
    kept: list[Cell] = []
    used = 0
    for cell in row:
        if used + cell[1] > room - 1:
            break
        kept.append(cell)
        used += cell[1]
    if room > 0:
        kept.append((ELLIPSIS, 1, kept[-1][2] if kept else ""))
    return spans_of(kept)


def count(n: int, noun: str) -> str:
    return f"{n:,} {noun}" if n == 1 else f"{n:,} {noun}s"


def seconds(value: float) -> str:
    """A time as "0.3s", "12s" or "4m 05s"."""
    if value < 10:
        return f"{value:.1f}s"
    if value < 60:
        return f"{value:.0f}s"
    minutes, rest = divmod(round(value), 60)
    if minutes < 60:
        return f"{minutes}m {rest:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"
