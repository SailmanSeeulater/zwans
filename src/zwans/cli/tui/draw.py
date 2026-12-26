"""Draws each block of the conversation as lines, and keeps them until the block changes.

Every detail starts folded to one line: a mark for how it went, what ran, on what, and to the
right what came of it. The triangle before it opens it.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from zwans.cli.render import SHELL_TOOLS, TODO_MARKS, _error_summary, _web_summary
from zwans.cli.tui import diff, markdown, said
from zwans.cli.tui.blocks import Block, Call, End, Note, Prompt, Reply, Said, Thought
from zwans.cli.tui.code import coloured
from zwans.cli.tui.text import (
    Action,
    Hit,
    Line,
    Span,
    clean,
    clip,
    clip_start,
    count,
    cut,
    fold,
    length,
    seconds,
    sides,
    width,
    wrap,
)

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
COLUMNS = re.compile(r"\s*\S.*?\S {2,}(?=\S)")
SHOWN = 12  # lines of a result when it's opened, before opening it all the way
PROMPT_ROWS = 6  # of a long message, such as one with a paste in it
MOST = 3_000  # lines of a result ever shown: the model's own copy is no longer than that
PATHS = frozenset({"Read", "Edit", "Write", "NotebookEdit", "Outline"})
NUMBERED = re.compile(r"^ *(\d+)\t(.*)$")
EXIT = re.compile(r"\(exit code (-?\d+)\)\s*$")
MARKS = {
    "ok": ("class:ok", "✓"),
    "failed": ("class:bad", "✗"),
    "denied": ("class:bad", "⊘"),
    "asking": ("class:accent class:strong", "?"),
    "waiting": ("class:accent class:strong", "?"),
    "stopped": ("class:quiet", "■"),
}


@dataclass
class Hands:
    """What a click in the conversation can do."""

    toggle: Callable[[Block], None]
    copy: Callable[[str], None]

    def copying(self, source: str) -> Action:
        return lambda: self.copy(source)


def spinner(now: float) -> str:
    return SPINNER[int(now * 10) % len(SPINNER)]


def lines(block: Block, room: int, hands: Hands, now: float | None = None) -> list[Line]:
    """The block as lines `room` cells wide, drawn again only when it or `room` has changed.
    One that's running is drawn each time, as its mark turns and its time counts."""
    live = isinstance(block, Call | Thought) and block.live
    key = (block.version, room)
    if not live and block.drawn is not None and block.drawn[0] == key:
        kept: list[Line] = block.drawn[1]
        return kept
    drawn = _draw(block, room, hands, time.time() if now is None else now)
    if not live:
        block.drawn = (key, drawn)
    return drawn


def _draw(block: Block, room: int, hands: Hands, now: float) -> list[Line]:
    indent = min(block.depth * 2, room // 3)
    inner = room - indent
    match block:
        case Prompt():
            drawn = _prompt(block, inner)
        case Reply():
            drawn = _reply(block, inner, hands)
        case Thought():
            drawn = _thought(block, inner, now)
        case Call():
            drawn = _call(block, inner, now)
        case Note():
            drawn = _note(block, inner, hands)
        case Said():
            drawn = _said(block, inner)
        case End():
            drawn = _end(block, inner)
        case _:
            drawn = []
    if block.folds and drawn:
        drawn[0].action = lambda: hands.toggle(block)
    if indent:
        for line in drawn:
            line.spans.insert(0, ("", " " * indent))
            line.hits = tuple(Hit(h.start + indent, h.end + indent, h.action) for h in line.hits)
    return drawn


# -- words


def _prompt(block: Prompt, room: int) -> list[Line]:
    if block.queued:
        text = clip(clean(block.said), max(room - 24, 10))
        left: list[Span] = [("class:accent", "↳ "), ("class:quiet", text)]
        return [Line(sides(left, [("class:faint", "read at its next step")], room))]
    shade = "class:prompt"
    mark = "↳ " if block.steered else "› "  # noqa: RUF001
    out: list[Line] = []
    rows = [
        row
        for text in clean(block.said).strip("\n").split("\n")
        for row in wrap([("", text)], room - 4)
    ]
    hidden = len(rows) - PROMPT_ROWS if block.folds and not block.open else 0
    if hidden > 0:
        rows = rows[:PROMPT_ROWS]
    for index, row in enumerate(rows):
        head = (f"{shade} class:prompt.mark", f" {mark}" if index == 0 else "   ")
        out.append(Line([head, *((f"{shade} {s}".strip(), t) for s, t in row)], fill=shade))
    if hidden > 0:
        more = f"   {count(hidden, 'more line')} ▸"
        out.append(Line([(f"{shade} class:accent", more)], fill=shade))
    if block.extra:
        extra = clip(f"with {clean(block.extra)}", room - 4)
        out.append(Line([(f"{shade} class:quiet", f"   {extra}")], fill=shade))
    return out


def _reply(block: Reply, room: int, hands: Hands) -> list[Line]:
    """The finished pieces are kept as drawn; only the one being written is laid out again."""
    pieces = block.drawn_pieces
    if pieces and pieces[0][0] != room:
        pieces.clear()
    for text in block.pieces[len(pieces) :]:
        pieces.append((room, markdown.draw(text, room, hands.copying)))
    out: list[Line] = []
    for _, piece in pieces:
        if out and piece:
            out.append(Line([]))
        out += piece
    if block.tail and block.shown:
        written = markdown.draw(markdown.healed(block.tail[: block.shown]), room, hands.copying)
        if out and written:
            out.append(Line([]))
        out += written
    return out


def _thought(block: Thought, room: int, now: float) -> list[Line]:
    text = " ".join(clean(block.said).split())
    if block.live:
        mark: Span = ("class:accent", spinner(now))
        name = "Thinking"
        tail = text[-max(room - 16, 10) :]  # its latest words, as they come
        shown = tail if tail == text else "…" + tail.partition(" ")[2]
    else:
        mark, name, shown = ("class:faint", "·"), "Thought", text
    left = [("class:faint", "▾ " if block.open else "▸ "), mark, ("class:quiet", f" {name}  ")]
    out = [Line([*left, ("class:faint", clip(shown, max(room - length(left), 4)))])]
    if block.open:
        out[0] = Line(left)
        for line in clean(block.said).strip().split("\n"):
            out += [Line([("", "    "), *r]) for r in wrap([("class:quiet", line)], room - 4)]
    return out


def _note(block: Note, room: int, hands: Hands) -> list[Line]:
    colour = {"ok": "class:ok", "warn": "class:warn", "bad": "class:bad"}.get(block.kind, "")
    text = clean(block.said)
    if block.mark == "≈":  # a compaction divides what's still word for word from what isn't
        fold_mark = ("▾ " if block.open else "▸ ") if block.folds else ""
        label = clip(f"{fold_mark}{text}", room - 6)
        rest = max(room - width(label) - 4, 0)
        out = [
            Line([("class:edge", "──"), ("class:quiet", f" {label} "), ("class:edge", "─" * rest)])
        ]
    else:
        head = ("▾ " if block.open else "▸ ") if block.folds else "  "
        style = colour or "class:quiet"
        rows = wrap([(style, text)], room - 4)
        out = [
            Line([("class:faint", head), (style, f"{block.mark} "), *row])
            if index == 0
            else Line([("", "    "), *row])
            for index, row in enumerate(rows)
        ]
    if block.open:
        for line in markdown.draw(block.more, room - 4, hands.copying):
            out.append(_moved(line, 4))
    return out


def _moved(line: Line, by: int) -> Line:
    hits = tuple(Hit(h.start + by, h.end + by, h.action) for h in line.hits)
    return Line([("", " " * by), *line.spans], fill=line.fill, hits=hits)


def _said(block: Said, room: int) -> list[Line]:
    out: list[Line] = []
    if block.command:
        out.append(Line([("class:accent", clip(clean(block.command), room))]))
    for row in said.spans(block.printed):
        text = "".join(piece for _, piece in row)
        columns = COLUMNS.match(text)  # a name and what it is stay in their own columns
        hang = columns.end() if columns else len(text) - len(text.lstrip())
        out += [Line([("", "  "), *piece]) for piece in wrap(row, room - 2, hang)]
    return out


def _end(block: End, room: int) -> list[Line]:
    parts = [seconds(block.took)] if block.took >= 0.05 else []
    if block.calls > 1:
        parts.append(count(block.calls, "model call"))
    if block.dollars:
        parts.append(f"${block.dollars:.4f}" if block.dollars < 1 else f"${block.dollars:.2f}")
    text = " · ".join(parts)
    return [Line([("class:accent class:strong", "Z "), ("class:faint", clip(text, room - 2))])]


# -- calls


def outcome(call: Call) -> str:
    """What came of a call, in a few words."""
    if call.state in ("running", "asking", "waiting"):
        return {"running": "", "asking": "waiting for you", "waiting": "waiting for you"}[
            call.state
        ]
    if call.state == "stopped":
        return "stopped"
    if call.name == "TodoWrite":
        todos = call.args.get("todos")
        todos = [t for t in todos if isinstance(t, dict)] if isinstance(todos, list) else []
        done = sum(todo.get("status") == "completed" for todo in todos)
        return f"{done} of {len(todos)} done"
    if call.state == "denied":
        return "you said no" if call.preview or not call.reason or call.allowed else "refused"
    content = call.result.strip()
    listed = content.splitlines()
    if code := EXIT.search(content):
        return f"exit {code[1]}"
    if call.state == "failed" or call.diff:
        return ""
    if call.name in ("web_search", "web_fetch") and len(listed) > 1:
        return clip(clean(_web_summary(call.name, listed)).partition(":")[0], 40)
    if len(listed) > 1:
        return count(len(listed), "line")
    return clip(clean(content), 32)


def _meta(call: Call, now: float) -> list[list[Span]]:
    """What's to the right of a call, the fullest first: later ones leave parts out, for
    when there's less room."""
    parts: list[tuple[int, list[Span]]] = []  # how soon each is dropped, and what it says
    if call.diff or (call.preview and call.live):
        added, removed = diff.counts(call.diff or call.preview)
        parts.append((0, [("class:ok", f"+{added}"), ("class:bad", f" -{removed}")]))
    if call.by == "zwans":
        parts.append((3, [("class:quiet", "by Zwans")]))
    if call.reviewed:
        parts.append((3, [("class:quiet", "reviewed")]))
        parts.append((4, [("class:faint", clip(clean(call.reviewed), 40))]))
    if call.allowed:
        parts.append((3, [("class:quiet", "you allowed")]))
    if came := outcome(call):
        failed = call.state in ("failed", "denied") or (
            came.startswith("exit ") and came != "exit 0"
        )
        waits = call.state in ("asking", "waiting")
        style = "class:warn" if failed else "class:accent" if waits else "class:quiet"
        parts.append((1 if not failed else 0, [(style, came)]))
    took = now - call.started if call.state == "running" else call.took
    if took is not None and (took >= 0.05 or call.state == "running"):
        parts.append((1, [("class:quiet", seconds(took))]))
    out = []
    for least in (5, 4, 3, 2, 1, 0):
        chosen = [spans for drop, spans in parts if drop < least]
        joined: list[Span] = []
        for spans in chosen:
            joined += [("class:faint", " · "), *spans] if joined else spans
        out.append(joined)
    return out


def _call(call: Call, room: int, now: float) -> list[Line]:
    if call.state == "running":
        mark: Span = ("class:accent", spinner(now))
    elif call.name == "TodoWrite" and call.state == "ok":
        mark = ("class:ok", "≡")
    elif call.state == "ok" and (code := EXIT.search(call.result)) and code[1] != "0":
        mark = ("class:warn", "!")
    else:
        mark = MARKS[call.state]
    name = "To-do" if call.name == "TodoWrite" else clean(call.name)
    head: list[Span] = [
        ("class:faint", "▾ " if call.open else "▸ "),
        mark,
        ("", " "),
        ("class:strong", name),
        ("", "  "),
    ]
    label = " ".join(clean(_label(call), exact=True).split())
    taken = length(head)
    wanted = min(width(label), max(room // 2 - taken, 12))
    right = next(
        (meta for meta in _meta(call, now) if taken + wanted + 2 + length(meta) <= room), []
    )
    free = max(room - taken - (length(right) + 2 if right else 0), 4)
    shown = clip_start(label, free) if call.name in PATHS else clip(label, free)
    out = [Line(sides(cut([*head, ("class:quiet", shown)], room), right, room))]
    if call.state == "failed" and not call.open and not EXIT.search(call.result):
        why = clip(clean(_error_summary(call.result)), room - 4)
        out.append(Line([("", "    "), ("class:bad", why)]))
    if call.state == "denied" and call.reason and not call.preview and not call.open:
        out.append(Line([("", "    "), ("class:quiet", clip(clean(call.reason), room - 4))]))
    if call.open:
        out += [_moved(line, 4) for line in _inside(call, room - 4, shown != label)]
    return out


def _label(call: Call) -> str:
    if call.name == "TodoWrite":
        todos = call.args.get("todos")
        for todo in todos if isinstance(todos, list) else []:
            if isinstance(todo, dict) and todo.get("status") == "in_progress":
                return str(todo.get("content", ""))
        return ""
    command = call.args.get("command")
    if call.name == "Bash" and isinstance(command, str):
        lines_ = command.strip().splitlines() or [""]
        more = f" (+{count(len(lines_) - 1, 'line')})" if len(lines_) > 1 else ""
        return lines_[0] + more
    return call.label


def _inside(call: Call, room: int, cut_short: bool) -> list[Line]:
    """What a call shows once it's open."""
    out: list[Line] = []
    if call.reviewed:
        out += _quiet(f"Reviewed: {call.reviewed}", room)
    for note in call.notes:
        out += _quiet(note, room)
    if call.state == "denied" and call.reason:
        out += _quiet(call.reason, room)
    if call.name == "TodoWrite":
        return out + _todos(call, room)
    command = call.args.get("command")
    if isinstance(command, str) and (cut_short or "\n" in command.strip()):
        for row in coloured(clean(command.strip(), exact=True), "bash"):
            out += [Line([("class:code", ""), *p], fill="class:code") for p in fold(row, room)]
    elif cut_short:
        out += _quiet(call.label if call.name not in PATHS else str(call.args.get("path")), room)
    if call.diff:
        return out + diff.draw(call.diff, room)
    if call.live and call.preview:
        return out + diff.draw(call.preview, room)
    if call.inside:
        return out  # its subagent's own blocks come next
    return out + _result(call, room)


def _quiet(text: str, room: int) -> list[Line]:
    return [
        Line(row)
        for line in clean(text, exact=True).strip().split("\n")
        for row in wrap([("class:quiet", line)], room)
    ]


def _todos(call: Call, room: int) -> list[Line]:
    out = []
    todos = call.args.get("todos")
    for todo in todos if isinstance(todos, list) else []:
        if not isinstance(todo, dict):
            continue
        out += todo_lines(str(todo.get("status", "")), str(todo.get("content", "")), room)
    return out


def todo_lines(status: str, content: str, room: int) -> list[Line]:
    mark = TODO_MARKS.get(status, "○")
    style = {"completed": "class:quiet", "in_progress": "class:strong"}.get(status, "")
    colour = {"completed": "class:ok", "in_progress": "class:accent"}.get(status, "class:quiet")
    rows = wrap([(style, " ".join(clean(content).split()))], room - 2)
    return [Line([(colour, f"{mark} " if i == 0 else "  "), *row]) for i, row in enumerate(rows)]


def _result(call: Call, room: int) -> list[Line]:
    text = call.result.strip("\n")
    if not text.strip():
        return _quiet("Nothing yet." if call.live else "It said nothing.", room)
    failed = call.state == "failed"
    shell = call.name in SHELL_TOOLS or EXIT.search(text) is not None
    rows = [line for line in clean(text, exact=True).split("\n")][-MOST:]
    if shell and EXIT.fullmatch(rows[-1]):
        rows.pop()  # the line above says so already
        if not any(row.strip() for row in rows):
            return _quiet("It printed nothing.", room)
    most = MOST if call.full else SHOWN
    hidden = len(rows) - most
    if hidden <= 2:  # not worth a line that says so
        hidden = 0
    call.clipped = hidden > 0
    shown = rows[hidden:] if shell else rows[: len(rows) - hidden]
    more = Line([("class:accent", f"{count(hidden, 'earlier line' if shell else 'more line')} ▸")])
    body = _numbered(call, shown, room) or [
        Line(piece)
        for row in shown
        for piece in fold([("class:bad" if failed else "class:quiet", row)], room)
    ]
    if not hidden:
        return body
    return [more, *body] if shell else [*body, more]


def _numbered(call: Call, rows: list[str], room: int) -> list[Line]:
    """A file as Read gave it: its line numbers apart from its lines, which are coloured."""
    if call.name != "Read":
        return []
    found = [NUMBERED.match(row) for row in rows]
    if not found or found[0] is None:
        return []
    source = "\n".join(m[2] if m else row for m, row in zip(found, rows, strict=True))
    digits = max(3, max(len(m[1]) for m in found if m))
    out: list[Line] = []
    path = str(call.args.get("path", ""))
    for match, row in zip(found, coloured(source, path=path), strict=False):
        number = f"{match[1] if match else '':>{digits}} "
        for index, piece in enumerate(fold(row, max(room - digits - 1, 8))):
            head = number if index == 0 else " " * (digits + 1)
            out.append(Line([("class:faint", head), *piece]))
    return out


def gap(before: Block, after: Block) -> int:
    """Blank lines between two blocks: none within a run of calls, unless one is open."""
    small = (Call, Note, Thought)
    if isinstance(before, small) and isinstance(after, small):
        shows = before.open and not (isinstance(before, Call) and before.inside)
        return 1 if shows or getattr(after, "mark", "") == "≈" else 0
    if isinstance(before, Prompt) and isinstance(after, Prompt) and after.queued:
        return 0
    return 1
