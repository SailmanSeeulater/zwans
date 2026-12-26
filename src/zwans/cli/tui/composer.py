"""The message being written: pasted text folded to a marker, and what Tab could complete."""

import re
from collections.abc import Callable
from pathlib import Path

from prompt_toolkit.auto_suggest import AutoSuggest
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.completion import CompleteEvent, Completion
from prompt_toolkit.filters import FilterOrBool
from prompt_toolkit.history import FileHistory, History, InMemoryHistory
from prompt_toolkit.layout.processors import Processor, Transformation, TransformationInput

from zwans.cli.input import ChatCompleter, Command
from zwans.cli.tui.pane import Row
from zwans.cli.tui.text import Line, Span, clean, clip, count, width

FOLDED_LINES = 5  # a paste with this many lines, or characters, shows as one marker
FOLDED_CHARS = 600
MARKER = re.compile(r"\[Pasted [\d,]+ (?:lines?|characters?) #(\d+)\]")
ANSWERS = frozenset({"y", "yes", "a", "always", "n", "no"})


class Composer:
    """The input line's text, what it was pasted, and its completions."""

    def __init__(
        self, history: Path | None, suggest: AutoSuggest, read_only: FilterOrBool = False
    ) -> None:
        kept: History = InMemoryHistory()
        if history is not None:
            history.parent.mkdir(parents=True, exist_ok=True)
            kept = FileHistory(str(history))
        self.buffer = Buffer(
            multiline=True, history=kept, auto_suggest=suggest, read_only=read_only
        )
        self.completer: ChatCompleter | None = None
        self.offered: list[Completion] = []
        self.at = 0
        self._pasted: dict[int, str] = {}
        self._dismissed = ""  # what was typed when the completions were closed

    @property
    def text(self) -> str:
        """What will be sent, with what was pasted in full."""
        return MARKER.sub(self._whole, self.buffer.text)

    def _whole(self, match: re.Match[str]) -> str:
        return self._pasted.get(int(match[1]), match[0])

    @property
    def drafting(self) -> bool:
        return bool(self.buffer.text.strip())

    def set(self, text: str) -> None:
        """Put a message back, to send again or change. A long one is folded as a paste is."""
        self.buffer.reset()
        self.paste(text)

    def paste(self, text: str) -> None:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        lines = text.count("\n") + 1
        if lines < FOLDED_LINES and len(text) <= FOLDED_CHARS:
            self.buffer.insert_text(text)
            return
        number = len(self._pasted) + 1
        self._pasted[number] = text
        what = count(lines, "line") if lines >= FOLDED_LINES else count(len(text), "character")
        self.buffer.insert_text(f"[Pasted {what} #{number}]")

    def take(self) -> str:
        """The message, which leaves the input line and joins the history."""
        text = self.text.strip()
        if text:
            self.buffer.history.append_string(text)
        self.clear()
        return text

    def clear(self) -> None:
        self.buffer.reset()
        self._pasted.clear()
        self.offered = []

    def delete_marker(self) -> bool:
        """Take out the whole marker the cursor is just after, if it is after one."""
        before = self.buffer.document.text_before_cursor
        found = next((m for m in MARKER.finditer(before) if m.end() == len(before)), None)
        if found is None:
            return False
        self.buffer.delete_before_cursor(len(found[0]))
        return True

    # -- completions

    def complete(self) -> None:
        """Work out what could be meant. Called when the text or the cursor has changed."""
        document = self.buffer.document
        before = document.text_before_cursor
        word = before.split()[-1] if before and not before[-1].isspace() else ""
        fits = before.startswith("/") or word.startswith("@")
        if self.completer is None or not fits or "\n" in before[:1] or before == self._dismissed:
            self.offered = []
            return
        self._dismissed = ""
        found = list(self.completer.get_completions(document, CompleteEvent()))
        if len(found) == 1 and before.endswith(found[0].text):
            found = []  # it's all there already
        self.offered = found[:200]
        self.at = 0

    def move(self, by: int) -> None:
        if self.offered:
            self.at = (self.at + by) % len(self.offered)

    def accept(self) -> None:
        """Take the completion that's chosen."""
        chosen = self.offered[self.at]
        self.buffer.delete_before_cursor(-chosen.start_position)
        ends = "" if chosen.text.endswith("/") else " "
        self.buffer.insert_text(chosen.text + ends)

    def dismiss(self) -> None:
        self._dismissed = self.buffer.document.text_before_cursor
        self.offered = []

    def draw(self, room: int, height: int, pick: Callable[[int], None]) -> list[Row]:
        top = max(0, min(self.at - height // 2, len(self.offered) - height))
        shown = self.offered[top : top + height]
        widest = max((width(clean(c.display_text)) for c in self.offered), default=0)
        widest = min(widest, room // 2)
        out = []
        for index, item in enumerate(shown, start=top):
            shade = "class:picked" if index == self.at else ""
            label = clip(clean(item.display_text), widest)
            pad = " " * (widest - width(label) + 3)
            spans: list[Span] = [
                (f"{shade} class:accent", "› " if index == self.at else "  "),  # noqa: RUF001
                (f"{shade} class:strong" if index == self.at else shade, label),
            ]
            if item.display_meta_text and room - widest > 20:
                about = clip(clean(item.display_meta_text), room - widest - 11)
                spans.append((f"{shade} class:quiet", pad + about))
            line = Line(spans, fill=shade, action=lambda index=index: pick(index))  # type: ignore[misc]
            out.append(Row(line, 1, room - 2))
        return out


class Markers(Processor):
    """Sets pasted text's markers apart from what was typed."""

    def apply_transformation(self, transformation_input: TransformationInput) -> Transformation:
        fragments = transformation_input.fragments
        text = "".join(fragment[1] for fragment in fragments)
        if "[Pasted " not in text:
            return Transformation(fragments)
        chars = [(style, char) for style, piece, *_ in fragments for char in piece]
        for found in MARKER.finditer(text):
            for index in range(found.start(), found.end()):
                chars[index] = (f"{chars[index][0]} class:paste", chars[index][1])
        return Transformation([(style, char) for style, char in chars])


def commands_for(commands: list[Command], workspace: Path) -> ChatCompleter:
    return ChatCompleter(sorted(commands, key=lambda command: command.name), workspace)
