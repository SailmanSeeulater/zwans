"""The interface itself: what's on the screen and where, and what the keys and clicks do to it.

It knows nothing of sessions or models. What it's asked to do goes to its `Actions`, which
app.py carries out; what happened comes back as events in the conversation.

Everything has a fixed place: the conversation, and docked under it, from the top, what needs
an answer, what's being chosen from, the message being written and the status line. Nothing
floats over anything else, so nothing is ever hidden behind something. `plan` gives each part
its rows for a window's size, once for each frame.
"""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.cursor_shapes import CursorShape
from prompt_toolkit.filters import Condition
from prompt_toolkit.input import Input
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.containers import Container, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.mouse_handlers import MouseHandlers
from prompt_toolkit.layout.processors import (
    AfterInput,
    AppendAutoSuggestion,
    ConditionalProcessor,
)
from prompt_toolkit.layout.screen import Screen, WritePosition
from prompt_toolkit.output import ColorDepth, Output
from prompt_toolkit.styles import DynamicStyle

from zwans.cli.input import NextSteps
from zwans.cli.tui import parts
from zwans.cli.tui.blocks import Block, Call, Conversation, Reply, Thought
from zwans.cli.tui.composer import ANSWERS, Composer, Markers
from zwans.cli.tui.draw import Hands
from zwans.cli.tui.markdown import Fence, split
from zwans.cli.tui.pane import Pane, Row
from zwans.cli.tui.parts import Facts, Home
from zwans.cli.tui.picker import Item, Picker
from zwans.cli.tui.question import Questions
from zwans.cli.tui.terminal import FRAME_END, FRAME_START
from zwans.cli.tui.text import Line, Span, clean, clip, count, width
from zwans.cli.tui.themes import Choices, Theme, find, style_for
from zwans.cli.tui.view import View, column

FRAME = 1 / 30  # seconds between frames while words are coming in
SPIN = 0.1  # and while there's only something running
SIDE = 36  # cells of the side pane
SIDE_FROM = 118  # it opens by itself in a window at least this wide
SIDE_LEAST = 84  # and in one narrower than this it takes the conversation's place
SAID_FOR = 2.5  # seconds a passing word, such as "Copied", stays on the status line
SMALLEST = (24, 8)


class Actions(Protocol):
    """What the interface asks for."""

    def send(self, text: str) -> None: ...
    def stop(self) -> bool: ...
    def leave(self) -> None: ...
    def palette(self) -> list[Item]: ...
    def sessions(self) -> None: ...
    def copy(self, text: str) -> bool: ...
    def typing(self) -> None: ...


@dataclass(frozen=True)
class Plan:
    """How many rows each part has, and the columns of the side pane."""

    title: int
    body: int
    rule: int
    question: int
    tray: int
    air: int  # a blank row over the message, when something's docked above it
    message: int
    foot: int  # and one under it
    status: int
    side: int


class Interface:
    def __init__(
        self,
        actions: Actions,
        choices: Choices,
        *,
        history: Any = None,
        dark: bool = True,
        depth: ColorDepth | None = None,
        input: Input | None = None,
        output: Output | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.actions = actions
        self.choices = choices
        self.dark = dark
        self.depth = depth or ColorDepth.DEPTH_24_BIT
        self.clock = clock
        self.theme: Theme = find(choices.theme, dark)
        self.facts = Facts()
        self.home = Home()
        self.hands = Hands(self.toggle, self.copy)
        self.conversation = Conversation()
        self.view = View(self.conversation, self.hands)
        self.questions = Questions(clock)
        self.composer = Composer(history, NextSteps(lambda: self.conversation.suggestions))
        self.picker: Picker | None = None
        self.finding = False
        self.showing_keys = False
        self.reading = False  # the arrows move in the conversation, not in the message
        self.side_here = False  # the side pane was asked for in a narrow window
        self.mouse = True
        self.filter = Buffer(multiline=False)
        self.quitting = 0.0  # when Ctrl+C was last pressed with nothing left to stop
        self._said = ("", 0.0)
        self._drawn_question = False
        self._ticking: asyncio.Task[None] | None = None
        self.size = (80, 24)

        self.composer.buffer.on_text_changed += self._typed
        self.composer.buffer.on_cursor_position_changed += lambda _: self.composer.complete()
        self.filter.on_text_changed += self._filtered

        dock = "class:dock"
        # An empty line's own suggestion is worked out only when the text changes, which is too
        # late for one that comes as a turn ends: `_placeholder` shows that.
        suggests = Condition(lambda: self.questions.now is None and bool(self.composer.buffer.text))
        quiet = Condition(lambda: not self.composer.buffer.text)
        self.message = Window(
            BufferControl(
                self.composer.buffer,
                input_processors=[
                    Markers(),
                    ConditionalProcessor(AppendAutoSuggestion("class:faint"), suggests),
                    ConditionalProcessor(AfterInput(self._placeholder), quiet),
                ],
            ),
            wrap_lines=True,
            style=dock,
            get_line_prefix=lambda number, wrapped: self._prefix(number, wrapped),
        )
        self.filter_line = Window(
            BufferControl(self.filter),
            height=1,
            style=dock,
            get_line_prefix=lambda number, wrapped: self._filter_prefix(),
        )
        # Keeps the keys while the arrows are in the conversation. It's never drawn.
        self.nowhere = Window(FormattedTextControl("", focusable=True), height=0)
        self.title = Pane(self._title, lambda: 1)
        self.body = Pane(self._body, lambda: 1, scroll=self._wheel)
        self.side = Pane(self._side, lambda: 1, style=dock)
        self.edge = Pane(self._edge, lambda: 1)
        self.rule = Pane(self._rule, lambda: 1, style=dock)
        self.question = Pane(self._question, lambda: 1, style=dock, scroll=self._scroll_question)
        self.tray = Pane(self._tray, lambda: 1, style=dock, scroll=self._scroll_tray)
        self.air = Pane(lambda width, height: (), lambda: 1, style=dock)
        self.prompt_air = Pane(lambda width, height: (), lambda: 1, style=dock)
        self.status = Pane(self._status, lambda: 1, style=dock)
        from zwans.cli.tui.keys import bindings  # it needs this class

        self.app: Application[int] = Application(
            layout=Layout(_Root(self), focused_element=self.message),
            key_bindings=bindings(self),
            style=DynamicStyle(lambda: style_for(self.theme, self.depth)),
            full_screen=True,
            mouse_support=Condition(lambda: self.mouse),
            color_depth=self.depth,
            min_redraw_interval=FRAME / 2,
            cursor=CursorShape.BEAM if self.depth != ColorDepth.DEPTH_1_BIT else None,
            input=input,
            output=output,
        )
        self.app.ttimeoutlen = 0.05  # an Esc by itself should act at once
        self.app.timeoutlen = 0.4
        self.app.before_render += lambda _: self.app.output.write_raw(FRAME_START)
        self.app.after_render += lambda _: self._rendered()

    # -- what it's showing

    def open(self, conversation: Conversation) -> None:
        """Show another conversation, from its end."""
        self.conversation = conversation
        self.view = View(conversation, self.hands)
        self.reading = False
        self.home.at = None
        self.refresh()

    @property
    def at_home(self) -> bool:
        return not self.conversation.blocks

    def refresh(self) -> None:
        """Draw again soon, and keep drawing while something moves."""
        self.app.invalidate()
        if self.app.is_running and (self._ticking is None or self._ticking.done()):
            self._ticking = asyncio.get_running_loop().create_task(self._tick())

    async def _tick(self) -> None:
        """Words come in bursts, and are shown at an even pace; a running step's mark turns
        and its time counts. Nothing is drawn while nothing moves."""
        spun = 0.0
        while self.conversation.running or self.facts.starting:
            wrote = self.conversation.advance()
            now = self.clock()
            if wrote or now - spun >= SPIN:
                spun = now
                self.app.invalidate()
            await asyncio.sleep(FRAME)

    def say(self, text: str) -> None:
        """A passing word on the status line."""
        self._said = (text, self.clock())
        self.app.invalidate()
        if self.app.is_running:
            loop = asyncio.get_running_loop()
            loop.call_later(SAID_FOR + 0.05, self.app.invalidate)

    @property
    def said(self) -> str:
        text, since = self._said
        return text if text and self.clock() - since < SAID_FOR else ""

    # -- layout

    def plan(self, room: int, height: int) -> Plan:
        self.size = (room, height)
        status = 1
        title = 2 if height >= 24 else 1 if height >= 16 else 0  # with a row of air
        rule = 1
        most = max(1, min(10, height // 3))
        if self.picker is not None or self.finding:
            message = 1
        else:
            message = max(
                1, min(most, self.message.preferred_height(self.dock(room)[1], most + 1).preferred)
            )
        foot = 1 if height >= 22 else 0
        air = 0
        left = height - status - title - rule - message - foot
        question = tray = 0
        now = self.questions.now
        if self.picker is not None:
            tray = self.picker.height(min(max(left // 2, 4), 16, left))
        elif now is not None:
            least = 0 if height < 14 else 3  # of the conversation, to see what led to it
            question = now.height(self.dock(room)[1] + 4, max(2, min(left - least - 1, 26)))
            air = 1 if left - question >= 1 else 0
        elif self.showing_keys:
            tray = min(len(parts.keys(self.dock(room)[1] + 4)), max(left - 2, 1))
        elif self.composer.offered:
            tray = min(len(self.composer.offered), 8, max(left // 2, 1))
        if tray and not air:
            air = 1 if height >= 20 else 0
        body = max(0, left - question - tray - air)
        side = 0
        if not self.at_home and self._has_side(room):
            side = SIDE if room >= SIDE_LEAST else room
        return Plan(title, body, rule, question, tray, air, message, foot, status, side)

    def dock(self, room: int) -> tuple[int, int]:
        """Where what's docked goes across: in line with the conversation above it."""
        if self.at_home:
            return parts.home_column(room)
        beside = self._has_side(room) and room >= SIDE_LEAST
        return column(room - (SIDE + 1 if beside else 0))

    def _docked(self, room: int, draw: Callable[[int], list[Row]]) -> list[Row]:
        left, across = self.dock(room)
        rows = draw(across + 4)  # a cell or two either side, for the shade of what's chosen
        for row in rows:
            row.x = max(0, row.x + left - 2)
        return rows

    def _has_side(self, room: int) -> bool:
        return self.choices.pane if room >= SIDE_FROM else self.side_here

    def toggle_side(self) -> None:
        if self.size[0] >= SIDE_FROM:
            self.choices.pane = not self.choices.pane
            self.choices.save()
        else:
            self.side_here = not self.side_here
        if self.at_home:
            self.say("It opens beside a conversation")

    # -- drawing each part

    @property
    def line(self) -> str:
        """What the dock's upper edge is drawn with: right at the top of its own shade, when
        it has one."""
        return "▔" if self.depth in (ColorDepth.DEPTH_8_BIT, ColorDepth.DEPTH_24_BIT) else "─"

    def _title(self, room: int, height: int) -> list[Row]:
        return [] if self.at_home else parts.title(self.facts, room)

    def _body(self, room: int, height: int) -> list[Row]:
        if self.at_home:
            return parts.home(self.home, self.facts, room, height, len(self.composer.buffer.text))
        return self.view.draw(room, height)

    def _side(self, room: int, height: int) -> list[Row]:
        return parts.side(self.facts, self.conversation, room, height, self.show_change)

    def _edge(self, room: int, height: int) -> list[Row]:
        return [Row(Line([("class:edge", "│")]))] * height

    def _rule(self, room: int, height: int) -> list[Row]:
        hint = ""
        covered = self._has_side(room) and room < SIDE_LEAST  # by the side pane
        if not self.view.follow and not self.at_home and not covered:
            new = f"{self.view.unseen} new " if self.view.unseen else ""
            hint = f" ↓ {new}below · End "
        spans: list[Span] = [("class:edge", self.line * (room - width(hint) - 2))]
        if hint:
            spans.append(("class:accent", hint))
        spans.append(("class:edge", self.line * 2))
        return [Row(Line(spans, action=self.view.to_end if hint else None))]

    def _question(self, room: int, height: int) -> list[Row]:
        question = self.questions.now
        if question is None:
            return []
        self._drawn_question = True
        ready = self.takes_keys
        if self.composer.drafting and not self.questions.turned:
            hint = "Tab to answer"
        elif question.words:
            hint = "or type your own answer"
        elif question.left is not None:
            hint = "Esc to decide later"
        else:
            hint = ""
        others = len(self.questions.waiting) - 1
        return self._docked(
            room, lambda wide: question.draw(wide, height, ready, hint, others, self._answer_click)
        )

    def _tray(self, room: int, height: int) -> list[Row]:
        if self.picker is not None:
            picker = self.picker
            return self._docked(room, lambda wide: picker.draw(wide, height, self.choose))
        if self.showing_keys:
            return self._docked(room, parts.keys)
        return self._docked(
            room, lambda wide: self.composer.draw(wide, height, self._complete_click)
        )

    def _status(self, room: int, height: int) -> list[Row]:
        return parts.status(self.facts, self.conversation, room, self.said, time.time())

    def _prefix(self, number: int, wrapped: int) -> Any:
        if number or wrapped:
            return [("", "   ")]
        style = "class:faint" if self.reading else "class:accent class:strong"
        return [(style, " › ")]  # noqa: RUF001

    def _placeholder(self) -> Any:
        """What could be written, in grey, while nothing is."""
        now = self.questions.now
        if now is not None:
            said = "Your own answer" if now.words else ""
        elif self.conversation.running:
            said = "Add something for its next step"
        elif self.at_home:
            said = "What should it do?   / commands   @ files"
        elif steps := self.conversation.suggestions:
            said = f"{clean(steps[0])}   → to take it"
        else:
            said = "Reply"
        return [("class:faint", clip(said, max(self.dock(self.size[0])[1] - 4, 0)))]

    def _filter_prefix(self) -> Any:
        if self.finding:
            view = self.view
            found = f"{view.match + 1} of {len(view.matches)}" if view.matches else "nothing"
            said = f" {found} " if view.query else " "
            return [("class:accent class:strong", " Find"), ("class:quiet", said)]
        return [("class:accent class:strong", " › ")]  # noqa: RUF001

    # -- keys and clicks

    @property
    def takes_keys(self) -> bool:
        """Whether a key typed now answers the question."""
        return (
            self.picker is None
            and not self.finding
            and self.questions.takes_keys(self.composer.drafting)
        )

    def _rendered(self) -> None:
        self.app.output.write_raw(FRAME_END)
        self.app.output.flush()
        if not self._drawn_question:
            return
        self._drawn_question = False
        fresh = self.questions.now is not None and self.questions.now.seen is None
        self.questions.drawn()
        if fresh:
            self._arm_later()

    def _arm_later(self) -> None:
        """Draw the answers as ready once they are."""
        wait = self.questions.settles_in()
        if wait and self.app.is_running:
            asyncio.get_running_loop().call_later(wait + 0.02, self.app.invalidate)

    def _typed(self, _: Buffer) -> None:
        self.questions.typed = self.clock()
        self._arm_later()
        self.composer.complete()
        self.quitting = 0.0
        if self.composer.buffer.text:
            self.showing_keys = False
            self.home.at = None
        self.actions.typing()

    def _filtered(self, _: Buffer) -> None:
        if self.finding:
            self.view.find(self.filter.text)
        elif self.picker is not None:
            self.picker.filter(self.filter.text)

    def focus(self) -> None:
        """Send keys to where they belong now."""
        if self.picker is not None or self.finding:
            target = self.filter_line
        elif self.reading:
            target = self.nowhere
        else:
            target = self.message
        self.app.layout.focus(target)
        self.app.invalidate()

    def pick(self, picker: Picker) -> None:
        """Open a list to choose from. The message being written is kept."""
        self.finding, self.showing_keys = False, False
        self.view.query = ""
        self.picker = picker
        self.filter.reset()
        self.focus()

    def choose(self, item: Item) -> None:
        self.picker = None
        self.filter.reset()
        self.focus()
        item.choose()

    def close_tray(self) -> bool:
        """Close what's open over the message. Whether there was anything."""
        if self.picker is not None:
            closed, self.picker = self.picker.closed, None
            self.filter.reset()
            if closed is not None:
                closed()
        elif self.finding:
            self.finding = False
            self.view.query = ""
            self.filter.reset()
            self.reading = self.view.selected is not None  # carry on from what was found
        elif self.showing_keys:
            self.showing_keys = False
        elif self.composer.offered:
            self.composer.dismiss()
        else:
            return False
        self.focus()
        return True

    def find(self) -> None:
        if self.at_home:
            return
        if self.picker is not None:
            self.close_tray()
        self.finding = True
        self.showing_keys = False
        self.filter.reset()
        self.focus()

    def read(self) -> None:
        """Move into the conversation, or the home screen's list."""
        self.showing_keys = False
        if self.at_home:
            if self.home.items:
                self.home.at = 0 if self.home.at is None else self.home.at
                self.reading = True
        else:
            self.reading = True
            if self.view.selected is None:
                self.view.select(-1)
        self.focus()

    def write(self) -> None:
        """Back to the message."""
        self.reading = False
        self.home.at = None
        self.view.selected = None
        self.focus()

    def toggle(self, block: Block) -> None:
        # Opening something at the end would push its first line out of sight.
        self.view.hold()
        self.conversation.toggle(block)
        if self.view.selected is not None or self.reading:
            self.view.selected = block
        self.refresh()

    def submit(self) -> None:
        """Enter, with a message written."""
        question = self.questions.now
        bare = self.composer.buffer.text.strip().lower()
        if question is not None:
            if question.words:
                if self.questions.settles_in(typed_counts=False) == 0:
                    question.answer(self.composer.take())
                return
            if bare in ANSWERS:
                # Typed as an answer, but perhaps before the question could be read.
                self.say("Tab, then y or n, answers the question")
                return
        text = self.composer.take()
        self.view.to_end()
        if text:
            self.actions.send(text)

    def answer(self, key: str) -> bool:
        """A key typed while a question takes them. Whether it was one of its answers."""
        question = self.questions.now
        if question is None:
            return False
        for choice in question.choices:
            if choice.key == key:
                question.answer(choice.value)
                self.refresh()
                return True
        return False

    def _answer_click(self, value: Any) -> None:
        if self.questions.now is not None and self.questions.takes_clicks():
            self.questions.now.answer(value)

    def _complete_click(self, index: int) -> None:
        self.composer.at = index
        self.composer.accept()

    def _wheel(self, by: int) -> None:
        self.view.scroll(by)

    def _scroll_question(self, by: int) -> None:
        if self.questions.now is not None:
            self.questions.now.scroll(by)

    def _scroll_tray(self, by: int) -> None:
        if self.picker is not None:
            self.picker.go(self.picker.at + (1 if by > 0 else -1))
        elif self.composer.offered:
            self.composer.move(1 if by > 0 else -1)

    # -- copying

    def copy(self, text: str) -> None:
        text = text.strip("\n")
        if not text:
            return
        lines = text.count("\n") + 1
        done = self.actions.copy(text)
        self.say(f"Copied {count(lines, 'line')}" if done else "Too long for this terminal to copy")

    def copy_selected(self) -> None:
        """Copy the selected block, or the last reply. One with code in it asks which part."""
        block = self.view.selected
        if block is None:
            replies = [b for b in self.conversation.blocks if isinstance(b, Reply)]
            if not replies:
                self.say("Nothing to copy yet")
                return
            block = replies[-1]
        code = [p for p in split(block.text) if isinstance(p, Fence)] if _written(block) else []
        if not code:
            self.copy(block.text)
            return
        items = [Item("The whole reply", lambda: self.copy(block.text), mark="¶")]
        for fence in code:
            first = clip(next((x for x in fence.source.split("\n") if x.strip()), ""), 50)
            items.append(
                Item(
                    first.strip() or "code",
                    lambda fence=fence: self.copy(fence.source),  # type: ignore[misc]
                    detail=fence.language,
                    right=count(fence.source.count("\n") + 1, "line"),
                    mark="≡",
                )
            )
        self.pick(Picker("Copy", items))

    def show_change(self, path: str) -> None:
        """Go to the last call that changed a file, from the side pane."""
        for call in reversed(self.conversation.calls.values()):
            if call.diff and path in call.diff and call.depth == 0:
                if self.size[0] < SIDE_LEAST:
                    self.side_here = False
                if not call.open:
                    self.conversation.toggle(call)
                self.view.selected = call
                self.view.draw(max(self.view._room, 1), max(self.view._height, 1))
                self.view.show(call)
                self.reading = True
                self.focus()
                return
        self.say("A command changed it, so there's no edit to show")

    @property
    def live(self) -> bool:
        return any(isinstance(b, Call | Thought) and b.live for b in self.conversation.blocks)


def _written(block: Block) -> bool:
    return isinstance(block, Reply)


class _Root(Container):
    """Gives each part its place."""

    def __init__(self, ui: Interface) -> None:
        self.ui = ui

    def reset(self) -> None:
        for child in self.get_children():
            child.reset()

    def preferred_width(self, max_available_width: int) -> Dimension:
        return Dimension()

    def preferred_height(self, width: int, max_available_height: int) -> Dimension:
        return Dimension()

    def get_children(self) -> list[Container]:
        ui = self.ui
        return [
            ui.title, ui.body, ui.edge, ui.side, ui.rule, ui.question, ui.tray, ui.air,
            ui.message, ui.filter_line, ui.nowhere, ui.prompt_air, ui.status,
        ]  # fmt: skip

    def write_to_screen(
        self,
        screen: Screen,
        mouse_handlers: MouseHandlers,
        write_position: WritePosition,
        parent_style: str,
        erase_bg: bool,
        z_index: int | None,
    ) -> None:
        room, height = write_position.width, write_position.height
        style = f"{parent_style} class:page"
        ui = self.ui

        def put(part: Container, x: int, y: int, across: int, down: int) -> None:
            if across > 0 and down > 0:
                place = WritePosition(x, y, across, down)
                part.write_to_screen(screen, mouse_handlers, place, style, True, z_index)

        if room < SMALLEST[0] or height < SMALLEST[1]:
            small = Pane(
                lambda across, down: [Row(Line([("", clip("Zwans needs more room", across))]))],
                lambda: height,
            )
            put(small, 0, 0, room, height)
            screen.show_cursor = False
            return
        plan = ui.plan(room, height)
        y = 0
        put(ui.title, 0, y, room, plan.title)
        y += plan.title
        if plan.side >= room:
            put(ui.side, 0, y, room, plan.body)
        else:
            main = room - plan.side - (1 if plan.side else 0)
            put(ui.body, 0, y, main, plan.body)
            put(ui.edge, main, y, 1 if plan.side else 0, plan.body)
            put(ui.side, main + 1, y, plan.side, plan.body)
        y += plan.body
        left, across = ui.dock(room)
        for part, rows in (
            (ui.rule, plan.rule),
            (ui.question, plan.question),
            (ui.tray, plan.tray),
            (ui.air, plan.air),
        ):
            put(part, 0, y, room, rows)
            y += rows
        line = ui.message if ui.picker is None and not ui.finding else ui.filter_line
        put(ui.prompt_air, 0, y, room, plan.message + plan.foot)
        put(line, left, y, across, plan.message)
        y += plan.message + plan.foot
        put(ui.status, 0, y, room, plan.status)
        screen.show_cursor = not ui.reading and not (ui.takes_keys and not ui.composer.drafting)
