"""What the person is being asked, and when a key may answer it.

An answer here is one key, with no Enter after it, so a key that was on its way to somewhere
else must never count: one typed before the question could be read, or in the middle of a
message as it appeared. A question takes keys only once it has been on the screen for a
moment, with nothing typed in that moment and no message begun. With a message begun, it waits
until the person turns to it with Tab. Until then what's typed goes on into the message, where
it can be seen, and nothing typed is lost.
"""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from zwans.cli.diffs import FILE_TOOLS, describe_write, edit_lines
from zwans.cli.tui import diff
from zwans.cli.tui.code import coloured
from zwans.cli.tui.pane import Row
from zwans.cli.tui.text import Hit, Line, Span, clean, clip, count, fold, length, width, wrap
from zwans.policy.engine import Approval, PermissionRequest

QUIET = 0.5  # seconds a question is on the screen, with nothing typed, before a key answers it


@dataclass
class Choice:
    key: str
    label: str
    value: Any
    also: str = ""  # said quietly after it, such as the rule "always" would add


@dataclass(eq=False)
class Question:
    title: str
    choices: list[Choice]
    answer: Callable[[Any], None]
    tool: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    preview: str | None = None
    body: list[str] = field(default_factory=list)  # more to read, a paragraph each
    words: bool = False  # it can be answered in the person's own words
    left: Callable[[], None] | None = None  # for Esc, when it can be left for later
    seen: float | None = None  # when it was first drawn
    top: int = 0  # how far down what it shows is scrolled
    at: int = 0  # the choice that's highlighted, for a list of them
    _lines: tuple[int, list[Line]] | None = None

    def details(self, room: int) -> list[Line]:
        """What the call would do, in full: nothing the person allows is left out of sight
        without a line that says so."""
        if self._lines is None or self._lines[0] != room:
            self._lines = (room, self._draw(room))
        return self._lines[1]

    def _draw(self, room: int) -> list[Line]:
        out: list[Line] = []
        for text in self.body:
            for line in clean(text, exact=True).split("\n"):
                out += [Line(row) for row in wrap([("class:quiet", line)], room)]
        for choice in self.choices:
            if choice.also and not self._said_beside(room):
                said = f"{choice.label} allows {clean(choice.also, exact=True)}"
                out += [Line(row) for row in wrap([("class:quiet", said)], room)]
        command = self.args.get("command")
        if self.tool in FILE_TOOLS and self.preview is not None:
            if self.tool == "Write":
                said = describe_write(self.preview).rstrip(":")
                out.append(Line([("class:quiet", clip(said, room))]))
            out += diff.draw(self.preview, room)
        elif self.tool == "Edit":
            out += diff.draw("\n".join(edit_lines(self.args)), room, bare=True)
        elif isinstance(self.args.get("content"), str) and self.tool == "Write":
            added = "\n".join(f"+{line}" for line in self.args["content"].splitlines())
            out += diff.draw(added, room, bare=True)
        elif isinstance(command, str) and command.strip() in self.title:
            pass  # the question says it in full
        elif isinstance(command, str):
            for row in coloured(clean(command.strip(), exact=True), "bash"):
                for piece in fold(row, room - 2):
                    spans = [(f"class:code {style}".strip(), text) for style, text in piece]
                    out.append(Line([("class:code", " "), *spans], fill="class:code"))
        else:
            for name, value in self.args.items():
                words = clean(str(value), exact=True)
                for index, row in enumerate(wrap([("", words)], max(room - 14, 10))):
                    head = clip(clean(name), 12) if index == 0 else ""
                    out.append(Line([("class:quiet", f"{head:<14}"), *row]))
        return out

    # -- drawing

    def height(self, room: int, most: int) -> int:
        inner = room - 4
        details = len(self.details(inner))
        needed = len(self._head(inner)) + details + self._foot_height(inner) + 1
        return max(2, min(needed, most))

    def _head(self, room: int) -> list[Line]:
        rows = wrap([("class:strong", clean(self.title, exact=True))], room - 2)
        return [
            Line([("class:accent class:strong", "? " if index == 0 else "  "), *row])
            for index, row in enumerate(rows)
        ]

    def _foot_height(self, room: int) -> int:
        return len(self.choices) if self.words else len(self._chips(room, True, None))

    def draw(
        self,
        room: int,
        height: int,
        ready: bool,
        hint: str,
        others: int,
        pick: Callable[[Any], None],
    ) -> list[Row]:
        """The question, as much of what it's about as fits, and the answers, which always
        show. `ready` is whether keys go to it now."""
        inner = room - 4
        head = self._head(inner)
        if others:
            head[-1].spans.append(("class:faint", f"  {count(others, 'more question')} after this"))
        foot = self._list(inner, ready, pick) if self.words else self._chips(inner, ready, pick)
        beside = foot and length(foot[-1].spans) + width(hint) + 3 <= inner
        if beside:
            gap = inner - length(foot[-1].spans) - width(hint)
            foot[-1].spans += [("", " " * gap), ("class:faint", hint)]
        between = Line([] if beside else [("class:faint", clip(hint, inner))])
        free = max(0, height - len(foot) - 1)
        head = head[: max(1, free)]
        lines = self.details(inner)
        space = height - len(head) - len(foot)
        if len(lines) > space > 0:
            room_for = max(0, space - 1)
            self.top = max(0, min(self.top, len(lines) - room_for))
            under = len(lines) - self.top - room_for
            said = f"{count(under, 'more line')} below" if under else "the end"
            above = f", {self.top} above" if self.top else ""
            rest = Line([("class:accent", clip(f"{said}{above}   ↑ ↓ to read it", inner))])
            lines = [*lines[self.top : self.top + room_for], rest]
        else:
            self.top = 0
            lines = lines[: max(0, space)]
        spare = height - len(head) - len(lines) - len(foot)
        return [Row(line, 2, inner) for line in [*head, *lines, *[between] * spare, *foot]]

    def scroll(self, by: int) -> None:
        self.top = max(0, self.top + by)

    def _said_beside(self, room: int) -> bool:
        """Whether what an answer covers fits beside it. If not it's said above, in full: it
        must never be cut short where it can be agreed to."""
        words = (f" {c.key} {c.label} {clean(c.also, exact=True)}   " for c in self.choices)
        return sum(width(said) for said in words) <= room

    def _chips(self, room: int, ready: bool, pick: Callable[[Any], None] | None) -> list[Line]:
        """The answers side by side, on as many rows as they need."""
        rows: list[Line] = []
        spans: list[Span] = []
        hits: list[Hit] = []

        def end_row() -> None:
            rows.append(Line(list(spans), hits=tuple(hits)))
            spans.clear()
            hits.clear()

        for index, choice in enumerate(self.choices):
            main = "class:chip.main" if index == 0 and ready else "class:chip"
            chip: list[Span] = [
                (f"{main} class:strong", f" {choice.key} "),
                (main, f"{choice.label} "),
            ]
            size = length(chip)
            if spans and length(spans) + size + 2 > room:
                end_row()
            if spans:
                spans.append(("", "  "))
            start = length(spans)
            spans += chip
            if pick is not None:
                value = choice.value
                hits.append(Hit(start, start + size, partial(pick, value)))
            if choice.also and self._said_beside(room):
                spans.append(("class:quiet", f" {clean(choice.also, exact=True)}"))
        end_row()
        return rows

    def _list(self, room: int, ready: bool, pick: Callable[[Any], None]) -> list[Line]:
        """The model's own question: its options, one to a row."""
        out = []
        for index, choice in enumerate(self.choices):
            chosen = ready and index == self.at
            shade = "class:picked" if chosen else ""
            label = clip(clean(choice.label), room - 6)
            value = choice.value
            out.append(
                Line(
                    [(f"{shade} class:accent", f" {choice.key}  "), (shade, label)],
                    fill=shade,
                    action=partial(pick, value),
                )
            )
        return out


def approval(request: PermissionRequest, answer: Callable[[Any], None]) -> Question:
    """Whether a tool call may run."""
    choices = [Choice("y", "Allow once", Approval.ONCE)]
    if request.rules:  # without them "always" couldn't take effect, as after untrusted content
        choices.append(Choice("a", "Always", Approval.ALWAYS, also=", ".join(request.rules)))
    choices.append(Choice("n", "No", Approval.NO))
    return Question(
        request.reason,
        choices,
        answer,
        tool=request.tool,
        args=request.args,
        preview=request.preview,
    )


def asked(question: str, options: Sequence[str], answer: Callable[[Any], None]) -> Question:
    """The model's own question."""
    choices = [Choice(str(n), option, option) for n, option in enumerate(options, 1)]
    return Question(question, choices, answer, words=True)


class Questions:
    """The questions waiting, the oldest first, and whether keys go to it."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self.waiting: list[Question] = []
        self.typed = 0.0  # when the person last typed something
        self.turned = False  # they turned to the question themselves

    @property
    def now(self) -> Question | None:
        return self.waiting[0] if self.waiting else None

    async def ask(self, make: Callable[[Callable[[Any], None]], Question]) -> Any:
        """Put a question, and wait for its answer. Taken away if the turn is stopped."""
        answered: asyncio.Future[Any] = asyncio.get_running_loop().create_future()

        def answer(value: Any) -> None:
            if not answered.done():
                answered.set_result(value)

        question = make(answer)
        self.waiting.append(question)
        try:
            return await answered
        finally:
            self.drop(question)

    def add(self, question: Question) -> None:
        self.waiting.append(question)

    def drop(self, question: Question) -> None:
        if question in self.waiting:
            self.waiting.remove(question)
            self.turned = False

    def drawn(self) -> None:
        """The screen has been drawn, with the first question on it."""
        if self.now is not None and self.now.seen is None:
            self.now.seen = self._clock()

    def settles_in(self, typed_counts: bool = True) -> float | None:
        """Seconds until it has been in sight, with nothing typed, for long enough; None when
        it isn't on the screen yet."""
        if self.now is None or self.now.seen is None:
            return None
        since = max(self.now.seen, self.typed) if typed_counts else self.now.seen
        return max(0.0, QUIET - (self._clock() - since))

    def takes_keys(self, drafting: bool) -> bool:
        """Whether a key typed now is an answer. `drafting` is whether a message is begun."""
        if self.turned:
            return self.settles_in(typed_counts=False) == 0
        return not drafting and self.settles_in() == 0

    def takes_clicks(self) -> bool:
        return self.settles_in(typed_counts=False) == 0
