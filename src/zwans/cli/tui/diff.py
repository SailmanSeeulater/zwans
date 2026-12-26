"""A change to files as rows a person can read: line numbers, a + or - on every changed line,
the code coloured, and the words that changed marked within the line."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from zwans.cli.tui.code import coloured
from zwans.cli.tui.text import Line, Span, cells, clean, clip_start, fold, spans_of

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")
WORD = re.compile(r"\w+|\s+|[^\w\s]")
ALIKE = 0.45  # how much two lines share before the words between them are worth marking


@dataclass
class _Row:
    sign: str  # "+", "-" or " "
    number: int | None
    text: str
    spans: list[Span]
    changed: list[tuple[int, int]]  # the characters that differ from the line it replaced


@dataclass
class FileChange:
    path: str
    hunks: list[tuple[str, list[_Row]]]  # what each is within, and its rows
    new: bool = False
    gone: bool = False

    @property
    def counts(self) -> tuple[int, int]:
        rows = [row for _, hunk in self.hunks for row in hunk]
        return sum(row.sign == "+" for row in rows), sum(row.sign == "-" for row in rows)


def scan(diff: str, bare: bool = False) -> list[FileChange]:
    """What a unified diff says, one entry per file, with nothing coloured yet.

    A hunk is read by the numbers of lines its header gives, as a removed "-- x" followed by
    an added "++ y" looks just like the start of another file, and would be taken for a title.
    With `bare`, every line is one of the change, as from an Edit's own words, and none has a
    number."""
    files: list[FileChange] = [FileChange("", [("", [])])] if bare else []
    old = new = 0  # the next line's number on each side
    left = [0, 0]  # how many the hunk still has of each
    lines = diff.split("\n")
    if lines[-1] == "":
        lines.pop()
    for index, raw in enumerate(lines):
        raw = raw.removesuffix("\r")
        inside = bare or left[0] > 0 or left[1] > 0
        if not inside:
            after = lines[index + 1] if index + 1 < len(lines) else ""
            if raw.startswith("--- ") and after.startswith("+++ "):
                path = raw[4:].strip()
                files.append(FileChange(path.removeprefix("a/"), [], new=path == "/dev/null"))
                continue
            if raw.startswith("+++ ") and files and not files[-1].hunks:
                path = raw[4:].strip()
                files[-1].gone = path == "/dev/null"
                if not files[-1].gone:
                    files[-1].path = path.removeprefix("b/")
                continue
        if raw.startswith("\\"):  # "\ No newline at end of file"
            continue
        if not files:
            files.append(FileChange("", []))
        if not inside and (found := HUNK.match(raw)):
            old, new = int(found[1]), int(found[3])
            left = [int(found[2] or 1), int(found[4] or 1)]
            files[-1].hunks.append((found[5].strip(), []))
            continue
        if not files[-1].hunks:
            files[-1].hunks.append(("", []))
        numbered = inside and not bare
        sign = raw[:1] if raw[:1] in ("+", "-") else " "
        text = clean(raw[1:] if raw[:1] in ("+", "-", " ") else raw, exact=True)
        number = (old if sign == "-" else new) if numbered else None
        files[-1].hunks[-1][1].append(_Row(sign, number, text, [("", text)], []))
        if sign != "+":
            old, left[0] = old + 1, left[0] - 1
        if sign != "-":
            new, left[1] = new + 1, left[1] - 1
    return files


def parse(diff: str, bare: bool = False) -> list[FileChange]:
    """The same, with the code coloured and the changed words marked."""
    files = scan(diff, bare)
    for file in files:
        for _, rows in file.hunks:
            _colour(rows, file.path)
            _pair(rows)
    return files


def _colour(rows: list[_Row], path: str) -> None:
    """Colour each side as a whole, so a string over several lines is still one."""
    for signs in ("- ", "+ "):
        side = [row for row in rows if row.sign in signs]
        source = coloured("\n".join(row.text for row in side), path=path)
        for row, spans in zip(side, source, strict=False):
            row.spans = spans


def _pair(rows: list[_Row]) -> None:
    """Mark the words that differ between a removed line and the one put in its place."""
    index = 0
    while index < len(rows):
        if rows[index].sign != "-":
            index += 1
            continue
        start = index
        while index < len(rows) and rows[index].sign == "-":
            index += 1
        middle = index
        while index < len(rows) and rows[index].sign == "+":
            index += 1
        for was, now in zip(rows[start:middle], rows[middle:index], strict=False):
            was.changed, now.changed = _words(was.text, now.text)


def _words(was: str, now: str) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    if len(was) > 2_000 or len(now) > 2_000:
        return [], []
    a, b = WORD.findall(was), WORD.findall(now)
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    same = sum(len("".join(a[m.a : m.a + m.size]).strip()) for m in matcher.get_matching_blocks())
    longest = max(len(was.strip()), len(now.strip()), 1)
    if same / longest < ALIKE:
        return [], []
    left: list[tuple[int, int]] = []
    right: list[tuple[int, int]] = []
    for kind, i, j, k, m in matcher.get_opcodes():
        if kind != "equal":
            left.append((len("".join(a[:i])), len("".join(a[:j]))))
            right.append((len("".join(b[:k])), len("".join(b[:m]))))
    return [r for r in left if r[0] < r[1]], [r for r in right if r[0] < r[1]]


def counts(diff: str) -> tuple[int, int]:
    """How many lines a diff adds and removes."""
    each = [file.counts for file in scan(diff)]
    return sum(added for added, _ in each), sum(removed for _, removed in each)


def draw(diff: str, room: int, named: bool = False, bare: bool = False) -> list[Line]:
    """The diff as lines `room` cells wide. A file is named when there are several, or when
    `named` asks for it. `bare` is for lines with no headers (see `scan`)."""
    files = parse(diff, bare)
    lines: list[Line] = []
    for file in files:
        if named or len(files) > 1:
            if lines:
                lines.append(Line([]))
            lines.append(Line(_title(file, room)))
        numbers = [row.number for _, rows in file.hunks for row in rows if row.number is not None]
        digits = max(3, len(str(max(numbers)))) if numbers else 0
        for at, (within, rows) in enumerate(file.hunks):
            if at:
                lines.append(Line([("class:faint", f"{'⋯':>{max(digits, 1)}}   {within}"[:room])]))
            for row in rows:
                lines += _draw_row(row, digits, room)
    return lines


def _title(file: FileChange, room: int) -> list[Span]:
    added, removed = file.counts
    end: list[Span] = [
        ("class:ok", f"  +{added}"),
        ("class:bad", f" -{removed}"),
    ]
    said = " new" if file.new else " deleted" if file.gone else ""
    path = clip_start(clean(file.path, exact=True), max(8, room - 20))
    return [("class:strong", path), ("class:quiet", said), *end]


def _draw_row(row: _Row, digits: int, room: int) -> list[Line]:
    kind = {"+": "class:diff.add", "-": "class:diff.del"}.get(row.sign, "")
    mark = {"+": " class:diff.add.mark", "-": " class:diff.del.mark"}.get(row.sign, "class:quiet")
    word = {"+": "class:diff.add.word", "-": "class:diff.del.word"}.get(row.sign, "")
    number = f"{row.number if row.number is not None else '':>{digits}} " if digits else ""
    spans = row.spans
    if row.changed:
        spans = _marked(spans, row.changed, word)
    margin = len(number) + 2
    out = []
    for index, piece in enumerate(fold(spans, max(room - margin, 8))):
        head: list[Span] = [
            (f"{kind} class:quiet".strip(), number if index == 0 else " " * len(number)),
            (f"{kind}{mark}".strip(), f"{row.sign} "),
        ]
        out.append(Line([*head, *((f"{kind} {s}".strip(), t) for s, t in piece)], fill=kind))
    return out


def _marked(spans: list[Span], changed: list[tuple[int, int]], word: str) -> list[Span]:
    """The spans with the characters in `changed` marked."""
    out: list[Span] = []
    at = 0
    for style, text in spans:
        for char in text:
            inside = any(start <= at < end for start, end in changed)
            out.append((f"{style} {word}".strip() if inside else style, char))
            at += 1
    return spans_of(cells(out))
