"""The full-screen interface in a real terminal: a pseudo-terminal with bash in it, so Ctrl+Z,
signals and what's left behind are the real thing."""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter
from tui_screen import Terminal, say, use

from zwans.messages import TextBlock
from zwans.providers.base import ModelResponse
from zwans.store import SessionStore

if sys.platform == "win32":
    pytest.skip("no pseudo-terminals on Windows", allow_module_level=True)

import fcntl
import pty
import select
import struct
import termios

from helpers import needs_bash

pytestmark = needs_bash

# What the interface turns on, and so has to turn off. "7" and "12" are the terminal's own.
MODES = {"1000", "1002", "1003", "1006", "1015", "1049", "2004", "2026"}


class Shell:
    """bash in a terminal of its own, and what that terminal shows."""

    def __init__(self, folder: Path, size: tuple[int, int] = (90, 26), **env: str) -> None:
        self.folder = folder
        self.terminal = Terminal(*size)
        self.raw = ""
        self.fd, self.inner = pty.openpty()
        self._size()

        def own_the_terminal() -> None:
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        source = str(Path(__file__).parent.parent / "src")
        # Newer versions of bash turn bracketed paste on at their prompt, which would look like
        # Zwans having left it on.
        inputrc = folder / "inputrc"
        inputrc.write_text("set enable-bracketed-paste off\n")
        kept = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "SYSTEMROOT")}
        self.process = subprocess.Popen(
            ["bash", "--norc", "--noprofile", "-i"],
            stdin=self.inner,
            stdout=self.inner,
            stderr=self.inner,
            cwd=folder,
            start_new_session=True,
            preexec_fn=own_the_terminal,
            env={
                "TERM": "xterm-256color",
                "LC_ALL": "C.UTF-8" if sys.platform == "linux" else "en_US.UTF-8",
                **kept,
                "HOME": str(folder),
                "INPUTRC": str(inputrc),
                "PY": sys.executable,  # so what's typed fits on a line, wherever Python is
                "ZWANS_CONFIG": str(folder / "zwans.toml"),
                "PYTHONPATH": os.pathsep.join(
                    [source, *filter(None, [os.environ.get("PYTHONPATH")])]
                ),
                "PS1": "ready> ",
                "BASH_SILENCE_DEPRECATION_WARNING": "1",
                "COLORFGBG": "15;0",
                **env,
            },
        )
        self.until("ready>")

    def _size(self) -> None:
        size = struct.pack("HHHH", self.terminal.rows, self.terminal.columns, 0, 0)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, size)

    def resize(self, columns: int, rows: int) -> None:
        self.terminal.resize(columns, rows)
        self.terminal.feed("\x1b[2J")  # so that what's seen next was drawn at this size
        self._size()  # which tells the program with SIGWINCH

    @property
    def text(self) -> str:
        return self.terminal.text

    def type(self, text: str) -> None:
        os.write(self.fd, text.encode())

    def read(self, patience: float = 0.05) -> None:
        while select.select([self.fd], [], [], patience)[0]:
            data = os.read(self.fd, 65536).decode(errors="ignore")
            self.raw += data
            self.terminal.feed(data)
            patience = 0.01

    def until(self, words: str, within: float = 20.0, gone: bool = False) -> None:
        ends = time.monotonic() + within
        while (words in self.text) is gone:
            assert time.monotonic() < ends, f"waited for {words!r} in:\n{self.text}"
            self.read()

    def settings(self) -> list[Any]:
        """How the terminal treats keys, once it's bash's again."""
        return termios.tcgetattr(self.fd)

    def zwans(self, args: str = "tui --fake-script script.json") -> None:
        self.type(f'"$PY" -m zwans {args}; echo ended $?\r')

    def pid(self) -> int:
        """The interface's process: bash's child."""
        listed = subprocess.run(
            ["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, check=True
        )
        pairs = [line.split() for line in listed.stdout.splitlines()]
        return next(int(pid) for pid, parent in pairs if parent == str(self.process.pid))

    def close(self) -> None:
        # The terminal goes first: that ends what still runs in it, and macOS holds on to a
        # process that ends with output nobody has read.
        os.close(self.inner)
        os.close(self.fd)
        self.process.kill()
        self.process.wait()


@pytest.fixture
def shell(tmp_path: Path) -> Iterator[Shell]:
    (tmp_path / "zwans.toml").write_text(
        f'home = "{tmp_path / "zwans"}"\ncheckpoints = false\nlsp = false\nweb = false\n'
    )
    scripted(tmp_path, say("Hello there."))
    shell = Shell(tmp_path)
    yield shell
    shell.close()


def scripted(folder: Path, *replies: ModelResponse) -> None:
    (folder / "script.json").write_bytes(TypeAdapter(list[ModelResponse]).dump_json(list(replies)))


def as_it_was(shell: Shell, before: list[Any]) -> None:
    """The terminal's modes, its key settings and what was on it are all back."""
    shell.until("ready>")
    shell.read()
    assert not shell.terminal.modes & MODES, shell.terminal.modes
    assert "25" in shell.terminal.modes  # the cursor
    # bash sets them for its prompt around the time it draws it, not at once.
    ends = time.monotonic() + 3
    while shell.settings() != before and time.monotonic() < ends:
        shell.read()
        time.sleep(0.02)
    assert shell.settings() == before
    assert "-m zwans" in shell.text and "▔▔" not in shell.text


def test_a_session_from_start_to_end(shell: Shell) -> None:
    script = use("Write", path="made.txt", content="one\ntwo\n"), say("**Done**, both lines.")
    scripted(shell.folder, *script)
    before = shell.settings()
    shell.zwans()
    shell.until("Watch the demo")
    assert "1049" in shell.terminal.modes
    shell.type("Make it\r")
    shell.until("Allow once")
    for size in ((60, 18), (140, 40), (90, 26)):  # while it asks
        shell.resize(*size)
        shell.until("Allow once")
        shell.until("two")
    assert not (shell.folder / "made.txt").exists()
    time.sleep(0.6)
    shell.type("y")
    shell.until("Done, both lines.")
    assert (shell.folder / "made.txt").read_text() == "one\ntwo\n"
    shell.type("\x04")
    shell.until("ended 0")
    as_it_was(shell, before)
    assert shell.terminal.strange == []


def test_ctrl_z_and_back(shell: Shell) -> None:
    before = shell.settings()
    shell.zwans()
    shell.until("Watch the demo")
    shell.type("half a message")
    shell.until("half a message")
    shell.type("\x1a")
    shell.until("Stopped")
    as_it_was(shell, before)
    shell.type("fg\r")
    shell.until("half a message")
    shell.read()
    assert "1049" in shell.terminal.modes and "›" in shell.text  # noqa: RUF001
    shell.type("\x03")
    shell.until("half a message", gone=True)
    shell.type("\x03\x03")
    shell.until("ready>")
    as_it_was(shell, before)


@pytest.mark.parametrize("sent", [signal.SIGTERM, signal.SIGHUP])
def test_being_told_to_end_puts_the_terminal_back_and_keeps_the_session(
    shell: Shell, sent: signal.Signals
) -> None:
    before = shell.settings()
    shell.zwans()
    shell.until("Watch the demo")
    shell.type("Hi\r")
    shell.until("Hello there.")
    os.kill(shell.pid(), sent)
    shell.until(f"ended {128 + sent}")
    as_it_was(shell, before)
    store = SessionStore(shell.folder / "zwans/sessions.db")
    assert [info.title for info in store.recent()] == ["Hi"]
    store.close()


def test_a_crash_puts_the_terminal_back_and_says_what_broke(shell: Shell) -> None:
    (shell.folder / "broken.py").write_text(
        "import sys\n"
        "from zwans.cli.tui import screen\n"
        "def broken(self, *a, **k):\n    raise RuntimeError('drew badly')\n"
        "screen.Interface.plan = broken\n"
        "from zwans.cli.app import app\n"
        "sys.argv = ['zwans', 'tui', '--fake-script', 'script.json']\n"
        "app()\n"
    )
    before = shell.settings()
    shell.type('"$PY" broken.py; echo ended $? # -m zwans\r')
    shell.until("ended 1")
    shell.until("drew badly")
    as_it_was(shell, before)


def test_the_config_chooses_it_and_no_terminal_means_the_line_chat(shell: Shell) -> None:
    config = shell.folder / "zwans.toml"
    config.write_text(config.read_text() + 'interface = "full"\n')
    shell.zwans("--fake-script script.json")
    shell.until("Watch the demo")
    shell.type("\x04")
    shell.until("ended 0")
    shell.type("clear\r")
    # With the output going elsewhere, there's nothing to draw on.
    shell.type(
        f"echo hello | {sys.executable} -m zwans --fake-script script.json | cat; echo piped\r"
    )
    shell.until("Hello there.")
    shell.until("piped")
    assert not shell.terminal.modes & MODES
    shell.type(f"clear; TERM=dumb {sys.executable} -m zwans --fake-script script.json\r")
    shell.until("ask")
    assert "1049" not in shell.terminal.modes and "▔▔" not in shell.text


def test_a_run_that_writes_json_never_opens_it(shell: Shell) -> None:
    config = shell.folder / "zwans.toml"
    config.write_text(config.read_text() + 'interface = "full"\n')
    shell.zwans("run hi --output json --fake-script script.json")
    shell.until("ended 0")
    assert '"status": "done"' in shell.text and "1049" not in shell.terminal.modes
    assert "▔▔" not in shell.text


def test_no_colour_when_asked_for_none(shell: Shell) -> None:
    shell.type("export NO_COLOR=1; clear\r")
    shell.read()
    shell.raw = ""
    shell.zwans()
    shell.until("Watch the demo")
    shell.read()
    assert "38;" not in shell.raw and "48;" not in shell.raw


def test_hostile_text_from_the_model_never_reaches_the_terminal(shell: Shell) -> None:
    evil = "\x1b]0;owned\x07\x1b[?1049l\x1b[2J\x9b31m"
    replies = (
        say(evil),
        ModelResponse(
            content=[TextBlock(text=f"```\n{evil}\n```")], stop_reason="end_turn", model="m"
        ),
    )
    scripted(shell.folder, *replies)
    shell.zwans()
    shell.until("Watch the demo")
    shell.type("Hi\r")
    shell.until("owned")
    shell.read()
    assert "\\x1b]0;owned" in shell.text and "1049" in shell.terminal.modes
    assert "\x1b]0;owned" not in shell.raw and "\x9b" not in shell.raw
