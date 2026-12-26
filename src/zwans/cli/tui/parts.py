"""The parts around the conversation: the title, the status line, the side pane, the home
screen and the list of keys."""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial

from zwans import __version__
from zwans.cli.tui import draw
from zwans.cli.tui.blocks import Conversation
from zwans.cli.tui.pane import Row
from zwans.cli.tui.picker import Item, columns
from zwans.cli.tui.text import (
    Line,
    Span,
    clean,
    clip,
    clip_start,
    length,
    seconds,
    sides,
    width,
    wrap,
)

Z_LARGE = (
    "▐█▛▀▀▀▀▀▀▜████▘",
    "▐▘      ▟███▛▘ ",
    "      ▗▟███▀   ",
    "     ▗████▘    ",
    "    ▟███▛▘     ",
    "  ▗▟███▛       ",
    " ▗████▘       ▟",
    "▄████▙▄▄▄▄▄▄▄██",
)
Z_SMALL = (
    "▛▀▀▀▜██▘",
    "   ▗██▘ ",
    "  ▟█▛   ",
    "▄██▙▄▄▄▟",
)
FULL_DRAFT = 90  # characters typed by when the Z on the home screen has filled

KEYS = (  # short enough for two columns in 60 cells
    ("Enter", "send"),
    ("Esc Enter", "new line"),
    ("Ctrl+C", "stop, or clear"),
    ("Ctrl+K", "every action"),
    ("Tab", "go up and read"),
    ("↑ ↓", "move, go back"),
    ("Space", "open or close"),
    ("c", "copy"),
    ("Ctrl+F", "find"),
    ("Ctrl+S", "sessions"),
    ("Ctrl+B", "side pane"),
    ("PgUp PgDn", "scroll"),
    ("End", "to the newest"),
    ("y a n", "answer"),
    ("/", "commands"),
    ("@", "send a file"),
    ("Ctrl+Z", "suspend"),
    ("Ctrl+D", "quit"),
)


@dataclass
class Facts:
    """What the parts say, worked out when something changes rather than for each frame."""

    folder: str = ""
    model: str = ""
    mode: str = ""
    title: str = ""
    dollars: float = 0.0
    budget: float | None = None
    tokens: int = 0  # in the context now
    compact_at: int = 0
    cached: float = 0.0  # how much of the input came from the cache
    problem: str = ""  # why there's no session, when there isn't
    starting: bool = False

    @property
    def full(self) -> float:
        return min(1.0, self.tokens / self.compact_at) if self.compact_at else 0.0


def money(dollars: float) -> str:
    return f"${dollars:.2f}" if dollars >= 0.995 or dollars == 0 else f"${dollars:.3f}"


def spent(facts: Facts) -> str:
    if facts.budget is None:
        return money(facts.dollars)
    return f"{money(facts.dollars)} of ${facts.budget:.2f}".removesuffix(".00")


def gauge(share: float, cells: int = 5) -> list[Span]:
    """How full the context is, as a bar that says it by shape too."""
    filled = min(cells, max(1 if share > 0 else 0, round(share * cells)))
    style = "class:bad" if share >= 0.95 else "class:warn" if share >= 0.8 else "class:accent"
    return [(style, "▰" * filled), ("class:faint", "▱" * (cells - filled))]


# -- title and status


def title(facts: Facts, room: int) -> list[Row]:
    inner = room - 4
    left: list[Span] = [("class:accent class:strong", "Z")]
    said = clip(" ".join(clean(facts.title).split()), max(inner - 4, 1))
    if said:
        left.append(("class:quiet", f"  {said}"))
    return [Row(Line(sides(left, [("class:faint", "? keys")], inner)), 2, inner)]


def status(facts: Facts, conversation: Conversation, room: int, said: str, now: float) -> list[Row]:
    """One row: where, with what, what it's doing, and what's used. Parts go, the least
    needed first, as there's less room."""
    inner = room - 4
    working = conversation.running or facts.starting
    step = "Starting" if facts.starting else conversation.step
    right_parts: list[tuple[int, list[Span]]] = []
    if facts.tokens:
        soon = (
            " compacts next" if facts.full >= 1 else " compacts soon" if facts.full >= 0.8 else ""
        )
        right_parts.append((3, [*gauge(facts.full), ("class:quiet", f" {facts.full:.0%}{soon}")]))
    if facts.model:
        right_parts.append((2, [("class:quiet", spent(facts))]))
    left_parts: list[tuple[int, list[Span]]] = []
    if said:
        left_parts.append((9, [("class:accent", clip(clean(said), max(inner - 18, 10)))]))
    elif working:
        took = "" if facts.starting else seconds(max(0.0, now - conversation.step_since))
        asks = step == "Waiting for you"
        mark = "?" if asks else draw.spinner(now)
        free = max(inner - 34, 12)
        left_parts.append(
            (
                9,
                [
                    ("class:accent", f"{mark} "),
                    ("" if not asks else "class:accent", clip(" ".join(clean(step).split()), free)),
                    ("class:quiet", f" {took}" if not asks else ""),
                ],
            )
        )
    quiet_parts = [(1, facts.folder), (5, facts.model), (4, facts.mode)]
    left_parts += [
        (rank if not working and not said else rank - 4, [("class:quiet", clean(text))])
        for rank, text in quiet_parts
        if text
    ]
    for least in range(-4, 9):
        left = _joined([spans for rank, spans in left_parts if rank > least])
        right = _joined([spans for rank, spans in right_parts if rank > least])
        if length(left) + length(right) + 3 <= inner:
            break
    return [Row(Line(sides(left, right, inner)), 2, inner)]


def _joined(parts: Sequence[list[Span]]) -> list[Span]:
    out: list[Span] = []
    for part in parts:
        if out:
            out.append(("", "   "))
        out += part
    return out


# -- side pane


def side(
    facts: Facts, conversation: Conversation, room: int, height: int, show: Callable[[str], None]
) -> list[Row]:
    """The files changed, what's to do, and what the context holds."""
    inner = room - 4
    sections: list[list[Line]] = []
    if conversation.todos:
        done = sum(state == "completed" for state, _ in conversation.todos)
        lines = [_heading("To do", f"{done} of {len(conversation.todos)}", inner)]
        for state, text in conversation.todos:
            lines += draw.todo_lines(state, text, inner)
        sections.append(lines)
    if conversation.changed:
        files = conversation.changed
        lines = [_heading("Files changed", str(len(files)), inner)]
        for path, file in files.items():
            counts: list[Span] = [
                ("class:ok", f"+{file.added}"),
                ("class:bad", f" -{file.removed}"),
            ]
            if file.status == "deleted":
                counts = [("class:quiet", "deleted")]
            name = clip_start(clean(path), inner - length(counts) - 2)
            lines.append(Line(sides([("", name)], counts, inner), action=partial(show, path)))
        sections.append(lines)
    if facts.tokens:
        sections.append(_context(facts, conversation, inner))
    if not sections:
        sections = [[Line([("class:faint", clip("Files and to-dos show here.", inner))])]]
    rows: list[Line] = []
    for index, lines in enumerate(sections):
        # The context is the last and always fits; what's above it is cut.
        after = sum(len(s) + 1 for s in sections[index + 1 :])
        free = max(3, height - len(rows) - after - 1)
        if len(lines) > free:
            hidden = len(lines) - free + 1
            lines = [*lines[: free - 1], Line([("class:faint", f"and {hidden} more")])]
        rows += [Line([]), *lines]
    return [Row(line, 2, inner) for line in rows[:height]]


def _heading(name: str, said: str, room: int) -> Line:
    return Line(sides([("class:strong", name)], [("class:quiet", said)], room))


def _context(facts: Facts, conversation: Conversation, room: int) -> list[Line]:
    lines = [
        _heading("Context", f"{_k(facts.tokens)} of {_k(facts.compact_at)}", room),
    ]
    split = conversation.context
    names = (
        ("messages", "Messages", "class:s1"),
        ("tool_results", "Tool results", "class:s2"),
        ("tools", "Tools", "class:s3"),
        ("system", "Instructions", "class:s4"),
    )
    total = sum(split.values())
    if total:
        used = max(1, round(room * facts.full))
        bar: list[Span] = []
        for index, (key, _, style) in enumerate(names):
            cells = round(used * split.get(key, 0) / total)
            bar.append((style, "█▓▒░"[index] * cells))  # told apart without colour too
        bar.append(("class:faint", "·" * max(0, room - length(bar))))
        lines.append(Line(bar))
        for index, (key, name, style) in enumerate(names):
            left: list[Span] = [(style, "█▓▒░"[index]), ("class:quiet", f" {name}")]
            lines.append(Line(sides(left, [("class:quiet", _k(split.get(key, 0)))], room)))
    else:
        lines.append(Line(gauge(facts.full, room)))
    if facts.cached:
        left = [("class:quiet", "Read from cache")]
        lines.append(Line(sides(left, [("class:quiet", f"{facts.cached:.0%}")], room)))
    return lines


def _k(tokens: int) -> str:
    if tokens < 1000:
        return str(tokens)
    return f"{tokens / 1000:.1f}k" if tokens < 10_000 else f"{tokens / 1000:.0f}k"


# -- home


@dataclass
class Home:
    items: list[Item] = field(default_factory=list)
    at: int | None = None  # the one the arrows are on

    def move(self, by: int) -> bool:
        """Whether there's still an item there: before the first is back to the message."""
        if not self.items:
            return False
        at = (-1 if by > 0 else len(self.items)) if self.at is None else self.at
        at += by
        self.at = at if 0 <= at < len(self.items) else None if at < 0 else len(self.items) - 1
        return self.at is not None


def home_column(room: int) -> tuple[int, int]:
    """Where the home screen goes across, and the message under it."""
    wide = min(room - 4, 72)
    return max(2, (room - wide) // 2), wide


def home(state: Home, facts: Facts, room: int, height: int, typed: int) -> list[Row]:
    """A new conversation: the Z, and the few ways to begin."""
    left, wide = home_column(room)
    groups = len({item.group for item in state.items})
    needed = len(state.items) + 2 * groups
    mark = Z_LARGE if height >= needed + 15 else Z_SMALL if height >= needed + 9 else ()
    rows: list[Line] = []
    share = min(1.0, typed / FULL_DRAFT)
    lit = round(len(mark) * share)  # it fills from its foot as a message is written
    for index, row in enumerate(mark):
        style = "class:accent" if index >= len(mark) - lit or not typed else "class:edge"
        rows.append(Line([(style, row)]))
    if mark:
        rows.append(Line([]))
    where = clip_start(clean(facts.folder), max(wide - 20, 8))
    said: list[Span] = [("class:strong", "Zwans"), ("class:faint", f"  {__version__}")]
    rows.append(Line(sides(said, [("class:quiet", where)], wide)))
    if facts.problem:
        rows.append(Line([]))
        for piece in wrap([("class:warn", clean(facts.problem))], wide):
            rows.append(Line(piece))
    group = None
    widest: dict[str, int] = {}
    for item in state.items:
        widest[item.group] = max(widest.get(item.group, 0), width(clean(item.label)))
    for index, item in enumerate(state.items):
        if item.group != group:
            group = item.group
            rows += [Line([]), Line([("class:faint", group)])]
        rows.append(_home_item(item, index == state.at, wide, min(widest[item.group], wide // 2)))
    top = max(0, (height - len(rows)) // 2 - (1 if mark else 0))
    return [Row(Line([]))] * top + [Row(line, left, wide) for line in rows][: height - top]


def _home_item(item: Item, chosen: bool, room: int, widest: int) -> Line:
    shade = "class:picked" if chosen else ""
    right = clean(item.right)
    free = room - 4 - (width(right) + 2 if right else 0)
    label = clip(" ".join(clean(item.label).split()), min(widest, free))
    spans: list[Span] = [
        (f"{shade} class:accent", f" {item.mark or '·'} "),
        (f"{shade} class:strong", label),
    ]
    spare = free - width(label) - 1
    if item.detail and spare > 10:
        gap = max(2, widest - width(label) + 2)
        detail = clip(" ".join(clean(item.detail).split()), spare - gap)
        spans += [(shade, " " * gap), (f"{shade} class:quiet", detail)]
    end: list[Span] = [(f"{shade} class:quiet", right)] if right else []
    row = [(style or shade, text) for style, text in sides(spans, end, room - 1)]
    return Line(row, fill=shade, action=item.choose)


def keys(room: int) -> list[Row]:
    return [Row(line, 2, room - 4) for line in columns(KEYS, room - 4)]


def ago(then: float, now: float | None = None) -> str:
    """How long ago, in as few words as say it."""
    past = max(0.0, (time.time() if now is None else now) - then)
    if past < 90:
        return "just now"
    if past < 5400:
        return f"{past / 60:.0f} min ago"
    if past < 129_600:
        return f"{past / 3600:.0f} h ago"
    days = round(past / 86_400)
    return f"{days} days ago" if days < 60 else f"{days // 30} months ago"
