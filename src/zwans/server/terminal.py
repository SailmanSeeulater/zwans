"""A terminal for a session: the person's own login shell, in the session's folder, shown in
the web UI.

It's for the person, not the model, so it runs as them and outside the session's sandbox,
like a terminal they opened themselves. Each open session has at most one, started when a
page first asks for it and kept while the session is open: closing the page only detaches
it, and coming back (a reload, or switching sessions and back) replays its recent output and
carries on. Several pages may watch it at once; what it prints goes to all of them, and any
of them can type.

The shell gets a pseudo-terminal (os.openpty) and a session of its own, with the terminal as
its controlling one, so job control and Ctrl+C work as usual. That takes a tiny helper
(SPAWN): the server runs threads, so forking with pty.fork() is unsafe, and subprocess can't
make a terminal the controlling one by itself.
"""

import asyncio
import contextlib
import errno
import logging
import os
import re
import signal
import struct
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zwans.executor.local import command_env, kill_tree, wait_exit

if sys.platform != "win32":  # Windows has no terminals of this kind; nor does Zwans there
    import fcntl
    import pwd
    import termios

log = logging.getLogger(__name__)

SCROLLBACK = 256 * 1024  # bytes of recent output kept for a page that attaches later
MAX_TERMINALS = 12  # running at once, across the server
MIN_SIZE, MAX_SIZE = 1, 500  # columns or rows
HIGH_WATER = 1024 * 1024  # bytes waiting for a slow page before the shell's output waits too
LOW_WATER = 256 * 1024
HANGUP_WAIT = 2.0  # seconds a shell has to exit after SIGHUP before it's killed
READ_BYTES = 65536
BUSY = "The terminal is busy with something. Finish it first, or copy the command."
ORDERS = "The shell may be in vi's command mode. Press Return there, then try again."
SILENT = "This shell doesn't say when it's ready for a command, so copy it instead."
PASTE = b"\x1b[200~%b\x1b[201~"
MAX_TYPED = 2_000  # characters of a command put at the prompt for the person

# Runs as the shell's first program: makes the terminal on its stdin its controlling one,
# then becomes the shell. It's started in a new session (start_new_session), which is what
# lets it take the terminal.
SPAWN = (
    "import fcntl, os, sys, termios\n"
    "fcntl.ioctl(0, termios.TIOCSCTTY, 0)\n"
    "os.execvp(sys.argv[1], sys.argv[1:])\n"
)

ESCAPES = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][A-Z0-9]|\x1b."
)
# A prompt for the rest of a command, as zsh's `quote>` or bash's `> `: what goes in there
# would be part of what's open.
OPENED = (
    "quote dquote bquote cmdsubst subsh cursh pipe for while until if then else elif case select "
    "function heredoc cmdand cmdor braceparam array math repeat foreach always"
)
OPEN_ENDED = re.compile(rf"^(?:(?:{'|'.join(OPENED.split())}) ?)*> ?$")
# Unicode's characters that are drawn as nothing, which Python counts as printable.
UNSEEN = re.compile(
    "[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0"
    "\U000e0000-\U000e0fff]"
)


def shows(text: str) -> bool:
    """Whether everything in a line can be seen: no control characters or direction marks, no
    characters drawn as nothing, and no space but the plain one."""
    return text.isprintable() and not UNSEEN.search(text)


class Prompt:
    """Whether the shell is waiting at a prompt, and an empty one, from what goes by.

    A line editor turns bracketed paste on as it starts to wait for a command and off as it
    takes one, so a shell that does that (zsh, fish, bash since 5.1) says when it's ready.
    Which program holds the terminal isn't enough: the shell holds it too while a builtin
    such as `read` waits, and while its startup files run. An older shell never says."""

    MODES = re.compile(rb"\x1b\[\?(2004|1049|1047|47)([hl])")
    # What a terminal sends by itself, in answer to a question or as its window gets focus.
    REPLIES = re.compile(
        rb"(?:\x1b\[[?>]?[\d;]*[cRn]|\x1b\[[IO]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\))+"
    )
    # An Esc that isn't the start of an arrow, Home, End or a paste.
    ESC = re.compile(rb"\x1b(?!\[[ABCDHF]|O[ABCDHF]|\[20[01]~)")

    def __init__(self) -> None:
        self.speaks = False  # it has said so at least once
        self.waiting = False
        self.typed = False  # something is on the line, or may be
        # Letters may be orders here, not text. In vi mode, bash stays in command mode when
        # Ctrl+C follows Esc: the new prompt is empty, but a paste there isn't taken as one.
        # Only Return is sure to bring it back.
        self.orders = False
        self._ahead = False  # typed while it was busy, for the next prompt to pick up
        self._screen = False  # a full-screen program, such as an editor, is showing
        self._tail = b""  # the end of the last output, where a code may have been cut

    @property
    def ready(self) -> bool:
        return self.waiting and not self._screen

    def printed(self, data: bytes) -> None:
        text = self._tail + data
        done = 0
        for found in self.MODES.finditer(text):
            done = found.end()
            on = found.group(2) == b"h"
            if found.group(1) != b"2004":
                self._screen = on
            elif on:
                self.speaks = self.waiting = True
                self.typed, self._ahead = self._ahead, False
            else:
                self.waiting = False
        self._tail = text[max(done, len(text) - 9) :]

    def pressed(self, data: bytes) -> None:
        if self.REPLIES.fullmatch(data):
            return
        if not self._screen:  # an editor's Esc is its own
            line = re.split(rb"[\r\n]", data)
            self.orders = bool(self.ESC.search(line[-1])) or (self.orders and len(line) == 1)
        # What follows the last Return or Ctrl+C is on the line after, not this one.
        parts = re.split(rb"[\r\n\x03]", data)
        if len(parts) > 1:
            self._ahead = bool(parts[-1])
        elif not self.ready:
            self._ahead = True
        if self.ready:
            self.typed = True


type Item = bytes | dict[str, Any] | None  # output, a control message, or the end


def login_shell() -> str:
    """The person's shell: $SHELL, else the one their account names, else /bin/sh."""
    candidates = [os.environ.get("SHELL", "")]
    if sys.platform != "win32":
        with contextlib.suppress(KeyError):
            candidates.append(pwd.getpwuid(os.getuid()).pw_shell)
    for shell in candidates:
        if shell and os.path.isabs(shell) and os.access(shell, os.X_OK):
            return shell
    return "/bin/sh"


def shell_env(session_id: str) -> dict[str, str]:
    """What the shell starts with: the server's environment without Zwans's credentials, as
    the model's commands get, for a terminal that shows colors."""
    env = command_env()
    env.pop("PYTHONUTF8", None)  # set for the model's commands, which Zwans decodes
    env["TERM"] = "xterm-256color"
    env["COLORTERM"] = "truecolor"
    env.setdefault("LANG", "en_US.UTF-8")
    env["ZWANS_SESSION"] = session_id
    return env


def clamp(value: object, default: int) -> int:
    """A size from a page: a whole number of columns or rows, within reason."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    return max(MIN_SIZE, min(MAX_SIZE, int(value)))


class Sink:
    """One page attached to the terminal: what's waiting to be sent to it, in order."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[Item] = asyncio.Queue()
        self.waiting = 0  # bytes of output in the queue

    def put(self, item: Item) -> None:
        if isinstance(item, bytes):
            self.waiting += len(item)
        self.queue.put_nowait(item)

    async def get(self) -> Item:
        item = await self.queue.get()
        if isinstance(item, bytes):
            self.waiting -= len(item)
        return item


class Terminal:
    """A session's terminal. Its shell may exit, by `exit` or a restart; then the next page
    to attach, or a restart, starts a fresh one."""

    def __init__(self, cwd: Path, session_id: str) -> None:
        self.cwd = cwd
        self.session_id = session_id
        self.shell = login_shell()
        self.cols, self.rows = 80, 24
        self.process: asyncio.subprocess.Process | None = None
        self._master: int | None = None
        self._scrollback = bytearray()
        self.prompt = Prompt()
        self._sinks: set[Sink] = set()
        self._paused = False  # not reading the shell's output until slow pages catch up
        self._ended = False  # the terminal has said nothing more will come
        self._unwritten = bytearray()  # typed input the shell hasn't taken yet
        self._watching: asyncio.Task[None] | None = None
        self._changing = asyncio.Lock()  # one start, restart or stop at a time
        self._quiet = False  # stopping it on purpose, so pages aren't told it exited
        # Closed with its session: nothing starts it again. A restart waiting on the lock
        # while it closed would otherwise start a shell nobody could reach or stop.
        self._closed = False

    @property
    def running(self) -> bool:
        return self.process is not None

    def started_message(self) -> dict[str, Any]:
        return {"type": "started", "shell": self.shell, "cwd": str(self.cwd)}

    async def ensure_started(self, allowed: Callable[[], bool] = lambda: True) -> bool:
        """Start the shell unless it's running. `allowed` is asked first, as whether the
        server has room for another; returns False when it hasn't."""
        async with self._changing:
            if self._closed:
                return False
            if self.running:
                return True
            if not allowed():
                return False
            await self._start()
            return True

    def attach(self, cols: object = None, rows: object = None) -> Sink:
        """A new page: it's sent that the shell started, then the recent output, then what
        comes. Nothing happens between those (no await), so it misses nothing."""
        sink = Sink()
        self._sinks.add(sink)
        if self.running:
            sink.put(self.started_message())
            if self._scrollback:
                sink.put(bytes(self._scrollback))
        if cols is not None or rows is not None:
            self.resize(cols, rows)
        return sink

    def detach(self, sink: Sink) -> None:
        self._sinks.discard(sink)
        self.drained()

    def write(self, data: bytes) -> None:
        """What a page typed or pasted."""
        if self._master is None or not data:
            return
        self.prompt.pressed(data)
        if self._unwritten:  # still writing earlier input: keep the order
            self._unwritten += data
            return
        try:
            written = os.write(self._master, data)
        except BlockingIOError:
            written = 0
        except OSError:
            return  # the shell has gone; its end is on its way
        if written < len(data):
            self._unwritten += data[written:]
            asyncio.get_running_loop().add_writer(self._master, self._write_more)

    def _write_more(self) -> None:
        if self._master is None:
            return
        try:
            written = os.write(self._master, self._unwritten)
        except BlockingIOError:
            return
        except OSError:
            written = len(self._unwritten)
        del self._unwritten[:written]
        if not self._unwritten:
            asyncio.get_running_loop().remove_writer(self._master)

    def type_command(self, text: object) -> str | None:
        """Put a command the page shows at the prompt, for the person to look at and run with
        Return: it never sends one. Returns why it can't.

        A command in a reply is the model's words, so it goes in only at a prompt that's
        waiting and empty (Prompt), and only if all of it shows. It goes in as a paste, which
        the shell's line editor takes as text whatever keys it would have been."""
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TYPED:
            return "That isn't a command."
        if not shows(text):
            return "It has characters that don't show, so it wasn't typed."
        if self._master is None or self.process is None:
            return "The shell isn't running."
        if not self.prompt.speaks:
            return SILENT
        if not self.prompt.ready or not self._has_keyboard():
            return BUSY
        if self.prompt.typed or OPEN_ENDED.search(self._last_line()):
            return "There's something at the prompt already. Run it or clear it (Ctrl+C) first."
        if self.prompt.orders:
            return ORDERS
        self.write(PASTE % text.encode())
        return None

    def _has_keyboard(self) -> bool:
        """Whether the shell itself has the terminal, not a program it runs."""
        if self._master is None or self.process is None:
            return False
        if sys.platform != "win32":
            with contextlib.suppress(OSError):
                return os.tcgetpgrp(self._master) == self.process.pid
        return False

    def _last_line(self) -> str:
        end = bytes(self._scrollback[-2_000:]).decode("utf-8", "replace")
        return ESCAPES.sub("", end).replace("\r", "\n").rpartition("\n")[2]

    def resize(self, cols: object, rows: object) -> None:
        self.cols, self.rows = clamp(cols, self.cols), clamp(rows, self.rows)
        if self._master is not None:
            _set_size(self._master, self.cols, self.rows)

    async def restart(self, allowed: Callable[[], bool] = lambda: True) -> bool:
        """Stop the shell, if it runs, and start a fresh one; every page attached stays
        attached and is told it started. False when `allowed` says there's no room."""
        async with self._changing:
            if self._closed:
                return False
            was_running = self.running
            await self._stop(quiet=True)
            if not was_running and not allowed():
                return False
            await self._start()
            return True

    async def close(self) -> None:
        """Stop the shell for good, as the session closes, and let the pages go."""
        async with self._changing:
            self._closed = True
            await self._stop(quiet=False)
        for sink in list(self._sinks):
            sink.put(None)
        self._sinks.clear()

    async def _start(self) -> None:
        master, slave = _open_pty()
        try:
            _set_size(master, self.cols, self.rows)
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",  # isolated: no site packages or PYTHON* variables, for a fast start
                "-c",
                SPAWN,
                self.shell,
                "-l",
                stdin=slave,
                stdout=slave,
                stderr=slave,
                cwd=self.cwd,
                env=shell_env(self.session_id),
                start_new_session=True,
            )
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)  # the shell has its own; the master sees it end when it does
        os.set_blocking(master, False)
        self._master, self.process = master, process
        self._scrollback.clear()
        self.prompt = Prompt()
        self._paused = self._ended = False
        self._unwritten.clear()
        asyncio.get_running_loop().add_reader(master, self._read)
        self._watching = asyncio.create_task(self._watch(process))
        self._tell(self.started_message())

    def _read(self) -> None:
        if self._master is None:
            return
        try:
            data = os.read(self._master, READ_BYTES)
        except BlockingIOError:
            return
        except OSError as exc:
            if exc.errno != errno.EIO:  # EIO: every copy of the terminal is closed
                log.warning("couldn't read session %s's terminal: %s", self.session_id, exc)
            data = b""
        if not data:
            # Nothing more will come; the shell's exit is seen by `_watch`.
            asyncio.get_running_loop().remove_reader(self._master)
            self._ended = True
            return
        self._output(data)

    def _output(self, data: bytes) -> None:
        self.prompt.printed(data)
        self._scrollback += data
        del self._scrollback[: max(0, len(self._scrollback) - SCROLLBACK)]
        self._tell(data)
        if any(sink.waiting > HIGH_WATER for sink in self._sinks) and self._master is not None:
            # A page that can't keep up holds the shell back, as a slow terminal would,
            # rather than letting what it hasn't sent grow without end.
            asyncio.get_running_loop().remove_reader(self._master)
            self._paused = True

    def drained(self) -> None:
        """A page has caught up: read the shell's output again once they all have."""
        if not self._paused or self._ended or self._master is None:
            return
        if all(sink.waiting < LOW_WATER for sink in self._sinks):
            self._paused = False
            asyncio.get_running_loop().add_reader(self._master, self._read)

    def _tell(self, item: Item) -> None:
        for sink in self._sinks:
            sink.put(item)

    async def _watch(self, process: asyncio.subprocess.Process) -> None:
        """Wait for the shell to exit by itself, then tell every page and let it go."""
        code = await process.wait()
        if self.process is not process or self._quiet:
            return  # being stopped on purpose; `_stop` tidies up
        self._drain()
        self._forget()
        await kill_tree(process)  # what it left running in its group
        self._tell({"type": "exit", "code": code})

    def _drain(self) -> None:
        """The last of the output, which may still be in the terminal after the shell exits."""
        if self._master is None:
            return
        for _ in range(64):
            try:
                data = os.read(self._master, READ_BYTES)
            except OSError:
                return
            if not data:
                return
            self._output(data)

    def _forget(self) -> None:
        """Close the terminal; the shell is gone or going."""
        master, self._master, self.process = self._master, None, None
        self._scrollback.clear()
        self._unwritten.clear()
        self._paused = False
        if master is not None:
            loop = asyncio.get_running_loop()
            loop.remove_reader(master)
            loop.remove_writer(master)
            os.close(master)

    async def _stop(self, quiet: bool) -> None:
        """Hang up on the shell and everything in its group, then kill what's left. With
        `quiet`, pages aren't told it exited, as when it's restarted."""
        process, watching = self.process, self._watching
        if process is None:
            return
        self._quiet = True
        try:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                if sys.platform != "win32":  # always: a shell only starts elsewhere
                    os.killpg(process.pid, signal.SIGHUP)
            if not await wait_exit(process, HANGUP_WAIT):
                log.info("session %s's shell ignored SIGHUP; killing it", self.session_id)
            await kill_tree(process)
            self._forget()
            if watching is not None:
                await asyncio.gather(watching, return_exceptions=True)
        finally:
            self._quiet = False
        if not quiet:
            self._tell({"type": "exit", "code": process.returncode})


def _open_pty() -> tuple[int, int]:
    if sys.platform != "win32":  # always: there are no terminals on Windows, refused earlier
        return os.openpty()
    raise OSError("There are no terminals on Windows.")


def _set_size(fd: int, cols: int, rows: int) -> None:
    if sys.platform != "win32":  # the block form, which type checkers on Windows skip
        with contextlib.suppress(OSError):
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


class Terminals:
    """Every session's terminal, by session id, and how many run at once."""

    def __init__(self, limit: int = MAX_TERMINALS) -> None:
        self.limit = limit
        self.by_session: dict[str, Terminal] = {}

    def running(self) -> int:
        return sum(1 for terminal in self.by_session.values() if terminal.running)

    def has_room(self) -> bool:
        return self.running() < self.limit

    def get(self, session_id: str, cwd: Path) -> Terminal:
        terminal = self.by_session.get(session_id)
        if terminal is None:
            terminal = self.by_session[session_id] = Terminal(cwd, session_id)
        return terminal

    async def close(self, session_id: str) -> None:
        terminal = self.by_session.pop(session_id, None)
        if terminal is not None:
            await terminal.close()

    async def close_all(self) -> None:
        for session_id in list(self.by_session):
            await self.close(session_id)
