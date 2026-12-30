"""A terminal just good enough to test the full-screen interface with, and a stage to run it on
in this process, with a scripted model."""

import asyncio
import io
import re
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from prompt_toolkit.data_structures import Size
from prompt_toolkit.input import PipeInput, create_pipe_input
from prompt_toolkit.output.vt100 import Vt100_Output
from pydantic import TypeAdapter
from wcwidth import wcwidth

from zwans.cli.tui.app import App, Options
from zwans.cli.tui.screen import Interface
from zwans.cli.tui.themes import Choices
from zwans.config import Config
from zwans.messages import TextBlock, ToolUseBlock
from zwans.providers.base import ModelResponse

SEQUENCE = re.compile(r"\x1b\[([?>=]?)([0-9;]*) ?([@-~])|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


class Terminal:
    """What a terminal shows after some output: its characters and which modes are on. Anything
    it doesn't know is kept in `strange`, so a test can say nothing strange got through."""

    def __init__(self, columns: int, rows: int) -> None:
        self.columns, self.rows = columns, rows
        self.cells = [[" "] * columns for _ in range(rows)]
        self.x = self.y = 0
        self.modes: set[str] = set()
        self.strange: list[str] = []
        self._rest = ""
        self._under: tuple[list[list[str]], int, int] | None = None  # the other screen

    @property
    def lines(self) -> list[str]:
        return ["".join(row).rstrip() for row in self.cells]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def resize(self, columns: int, rows: int) -> None:
        self.cells = [
            [
                (self.cells[y][x] if y < self.rows and x < self.columns else " ")
                for x in range(columns)
            ]
            for y in range(rows)
        ]
        self.columns, self.rows = columns, rows
        self.x, self.y = min(self.x, columns - 1), min(self.y, rows - 1)

    def feed(self, data: str) -> None:
        data, self._rest = self._rest + data, ""
        at = 0
        while at < len(data):
            char = data[at]
            if char == "\x1b":
                found = SEQUENCE.match(data, at)
                if found is None:
                    if len(data) - at < 30:  # cut off; the rest is still to come
                        self._rest = data[at:]
                        return
                    self.strange.append(data[at : at + 8])
                    at += 1
                    continue
                self._sequence(found)
                at = found.end()
                continue
            at += 1
            if char == "\r":
                self.x = 0
            elif char == "\n":
                self.y = min(self.y + 1, self.rows - 1)
            elif char == "\x08":
                self.x = max(0, self.x - 1)
            elif char < " " or "\x7f" <= char < "\xa0":
                self.strange.append(char)
            else:
                self._put(char)

    def _put(self, char: str) -> None:
        wide = wcwidth(char)
        if wide == 0 and self.x:
            before = self.x - 1
            while before and not self.cells[self.y][before]:
                before -= 1
            self.cells[self.y][before] += char
        elif wide > 0 and self.x < self.columns:
            self.cells[self.y][self.x] = char
            for covered in range(self.x + 1, min(self.x + wide, self.columns)):
                self.cells[self.y][covered] = ""
            self.x += wide

    def _sequence(self, found: re.Match[str]) -> None:
        if found[0].startswith("\x1b]"):
            self.strange.append(found[0])
            return
        kind, numbers, final = found.groups()
        first = int(numbers.split(";")[0] or 0) if numbers else 0
        if kind == "?" and final in "hl":
            for mode in numbers.split(";"):
                (self.modes.add if final == "h" else self.modes.discard)(mode)
                if mode == "1049":
                    self._other_screen(final == "h")
        elif final == "A":
            self.y = max(0, self.y - max(first, 1))
        elif final == "B":
            self.y = min(self.rows - 1, self.y + max(first, 1))
        elif final == "C":
            self.x = min(self.columns, self.x + max(first, 1))
        elif final == "D":
            self.x = max(0, self.x - max(first, 1))
        elif final == "H":
            row, _, column = numbers.partition(";")
            self.y, self.x = int(row or 1) - 1, int(column or 1) - 1
        elif final == "J":
            below = range(0 if first == 2 else self.y + 1, self.rows)
            for y in below:
                self.cells[y] = [" "] * self.columns
            if first != 2:
                self.cells[self.y][self.x :] = [" "] * (self.columns - self.x)
        elif final == "K":
            self.cells[self.y][self.x :] = [" "] * (self.columns - self.x)
        elif final not in "mqnc":
            self.strange.append(found[0])

    def _other_screen(self, on: bool) -> None:
        if on and self._under is None:
            self._under = self.cells, self.x, self.y
            self.cells = [[" "] * self.columns for _ in range(self.rows)]
        elif not on and self._under is not None:
            self.cells, self.x, self.y = self._under
            self._under = None


class _Wire(io.StringIO):
    """Where the interface writes: straight into the terminal."""

    def __init__(self, terminal: Terminal) -> None:
        super().__init__()
        self.terminal = terminal
        self.raw = ""

    def write(self, text: str) -> int:
        self.raw += text
        self.terminal.feed(text)
        return len(text)

    def isatty(self) -> bool:
        return True


class Quiet:
    """Actions that only remember what was asked for."""

    def __init__(self) -> None:
        self.asked: list[Any] = []

    def send(self, text: str) -> None:
        self.asked.append(("send", text))

    def stop(self) -> bool:
        self.asked.append("stop")
        return False

    def leave(self) -> None:
        self.asked.append("leave")

    def palette(self) -> list[Any]:
        return []

    def sessions(self) -> None:
        self.asked.append("sessions")

    def copy(self, text: str) -> bool:
        self.asked.append(("copy", text))
        return True

    def typing(self) -> None:
        pass


class Stage:
    def __init__(self, terminal: Terminal, wire: _Wire, keys: PipeInput) -> None:
        self.terminal, self.wire, self.pipe = terminal, wire, keys
        self.app: Any = None
        self.ui: Interface
        self.task: asyncio.Task[Any]

    @property
    def text(self) -> str:
        return self.terminal.text

    async def keys(self, text: str) -> None:
        """Press keys, and let what they do be drawn."""
        self.pipe.send_text(text)
        await self.settle()

    async def settle(self) -> None:
        """Let what was asked for be drawn. A busy machine can still have the drawing to do
        after the pause, so one that's due is waited for."""
        await asyncio.sleep(0.06)
        app = self.ui.app
        if app.invalidated:
            drawn = app.render_counter
            await self.until(lambda: app.render_counter > drawn or not app.is_running)

    async def until(self, words: str | Callable[[], bool], within: float = 30.0) -> None:
        """Wait for some words on the screen, or for something to be so. A turn with snapshots
        runs git several times, which can take a busy machine many seconds."""
        ends = asyncio.get_running_loop().time() + within
        while not (words in self.text if isinstance(words, str) else words()):
            if self.task.done():
                raise AssertionError(f"it ended: {self.task}\n{self.text}")
            if asyncio.get_running_loop().time() > ends:
                raise AssertionError(f"never saw {words!r} in:\n{self.text}")
            await asyncio.sleep(0.01)

    def resize(self, columns: int, rows: int) -> None:
        self.terminal.resize(columns, rows)
        self.ui.app._on_resize()


@asynccontextmanager
async def interface(
    home: Path, size: tuple[int, int] = (100, 30), actions: Any = None, **options: Any
) -> AsyncIterator[Stage]:
    """The interface by itself, with no session behind it."""
    terminal = Terminal(*size)
    wire = _Wire(terminal)
    with create_pipe_input() as keys:
        stage = Stage(terminal, wire, keys)
        stage.ui = Interface(
            actions or Quiet(),
            Choices(home),
            input=keys,
            output=Vt100_Output(wire, lambda: Size(terminal.rows, terminal.columns)),
            **options,
        )
        stage.task = asyncio.create_task(stage.ui.app.run_async(set_exception_handler=False))
        await stage.until(lambda: stage.ui.app.is_running)
        try:
            yield stage
        finally:
            if not stage.task.done():
                stage.ui.app.exit(result=0)
            await stage.task


def a_config(tmp_path: Path, checkpoints: bool = False) -> Config:
    return Config(
        home=tmp_path / "home", checkpoints=checkpoints, lsp=False, web=False, executor="local"
    )


@asynccontextmanager
async def zwans(
    tmp_path: Path,
    script: Sequence[ModelResponse] = (),
    size: tuple[int, int] = (100, 30),
    checkpoints: bool = False,
    **options: Any,
) -> AsyncIterator[Stage]:
    """All of it, with a model that answers with `script`."""
    terminal = Terminal(*size)
    wire = _Wire(terminal)
    workspace = tmp_path / "project"
    workspace.mkdir(exist_ok=True)
    replies = tmp_path / "script.json"
    replies.write_bytes(TypeAdapter(list[ModelResponse]).dump_json(list(script)))
    config = a_config(tmp_path, checkpoints)
    with create_pipe_input() as keys:
        stage = Stage(terminal, wire, keys)
        stage.app = App(
            config,
            {},
            Options(workspace, fake_script=replies, **options),
            Choices(config.home),
            input=keys,
            output=Vt100_Output(wire, lambda: Size(terminal.rows, terminal.columns)),
        )
        stage.ui = stage.app.ui
        stage.task = asyncio.create_task(stage.app.run())
        await stage.until(lambda: stage.ui.app.is_running)
        await stage.settle()
        try:
            yield stage
        finally:
            stage.app.leave()
            await asyncio.gather(stage.task, return_exceptions=True)
            await stage.app.close()


def say(text: str) -> ModelResponse:
    return ModelResponse(content=[TextBlock(text=text)], stop_reason="end_turn", model="m")


def use(name: str, call: str = "c1", **args: Any) -> ModelResponse:
    return ModelResponse(
        content=[ToolUseBlock(id=call, name=name, input=args)], stop_reason="tool_use", model="m"
    )
