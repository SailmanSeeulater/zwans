"""The person's terminal in the web UI: their own shell, in the session's folder, kept while
the session is open (server/terminal.py)."""

import asyncio
import contextlib
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from helpers import process_gone
from starlette.websockets import WebSocketDisconnect
from test_server import AUTH, TOKEN, Server

from zwans.config import Config
from zwans.providers.fake import FakeProvider
from zwans.server.app import ServerSettings, create_app
from zwans.server.terminal import Prompt, Terminals, clamp, shell_env

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="no terminals on Windows")


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    # A plain shell and an empty home, so nobody's startup files run.
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ENV", "")
    s = Server(tmp_path)
    with s.client:
        yield s


def terminal(server: Server, session_id: str, **size: int) -> Any:
    ws = server.client.websocket_connect(f"/api/sessions/{session_id}/terminal")
    ws.__enter__()
    ws.send_json({"type": "auth", "token": TOKEN, **size})
    return ws


class Screen:
    """What one socket has been sent: the shell's output, and the control messages."""

    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.output = b""
        self.controls: list[dict[str, Any]] = []

    def receive(self, patience: float = 20.0) -> Any:
        """The next message. A socket's own receive waits for ever, so a mark that never comes
        would hang the whole run, rather than fail the test that waits for it."""
        got: list[Any] = []

        def wait() -> None:
            with contextlib.suppress(BaseException):  # the socket closing under it, at the end
                got.append(self.ws.receive())

        waiting = threading.Thread(target=wait, daemon=True)
        waiting.start()
        waiting.join(patience)
        if not got:
            raise AssertionError(f"nothing more came after {self.output[-500:]!r}")
        return got[0]

    def run(self, command: str, number: int) -> str:
        """Type a command, then wait for a mark only its output has: the mark as typed is
        `M$((n+1))`, which the shell echoes back as it was typed, and prints as `M<n+1>`.
        Returns what the shell printed after the mark it echoed."""
        self.ws.send_bytes(f"{command}; echo M$(({number}+1))K\n".encode())
        return self.until(f"M{number + 1}K".encode())

    def until(self, mark: bytes) -> str:
        start = len(self.output)
        while mark not in self.output[start:]:
            message = self.receive()
            if message["type"] == "websocket.close":
                raise AssertionError(f"closed before {mark!r}: {self.output[-500:]!r}")
            if message.get("bytes") is not None:
                self.output += message["bytes"]
            elif message.get("text") is not None:
                self.controls.append(json.loads(message["text"]))
        return self.output[start:].decode(errors="replace")

    def control(self, kind: str) -> dict[str, Any]:
        """The next control message of a kind, reading output until it comes."""
        while True:
            found = [c for c in self.controls if c["type"] == kind]
            if found:
                self.controls.remove(found[0])
                return found[0]
            message = self.receive()
            if message["type"] == "websocket.close":
                raise AssertionError(f"closed before {kind}")
            if message.get("bytes") is not None:
                self.output += message["bytes"]
            else:
                self.controls.append(json.loads(message["text"]))


def pid_of(screen: Screen, number: int) -> int:
    printed = screen.run("echo P$((0))ID:$$", number)
    found = re.search(r"P0ID:(\d+)\r?\n", printed)
    assert found, printed
    return int(found.group(1))


def test_the_terminal_starts_in_the_workspace(server: Server) -> None:
    session_id = server.new_session(FakeProvider([]))
    ws = terminal(server, session_id, cols=90, rows=30)
    try:
        screen = Screen(ws)
        started = screen.control("started")
        printed = screen.run("echo D$((0))IR:$(pwd -P)", 1)
        size = screen.run("stty size", 2)
    finally:
        ws.__exit__(None, None, None)

    assert started == {
        "type": "started",
        "shell": "/bin/sh",
        "cwd": str(server.workspace.resolve()),
    }
    found = re.search(r"D0IR:(.+?)\r?\n", printed)
    assert found and Path(found.group(1)).resolve() == server.workspace.resolve()
    assert "30 90" in size


def test_resizing_the_terminal_tells_the_shell(server: Server) -> None:
    session_id = server.new_session(FakeProvider([]))
    ws = terminal(server, session_id)
    try:
        screen = Screen(ws)
        screen.control("started")
        before = screen.run("stty size", 1)
        ws.send_json({"type": "resize", "cols": 120, "rows": 40})
        after = screen.run("stty size", 2)
        ws.send_json({"type": "resize", "cols": 9999, "rows": 0})
        clamped = screen.run("stty size", 3)
    finally:
        ws.__exit__(None, None, None)

    assert "24 80" in before
    assert "40 120" in after
    assert "1 500" in clamped


def test_coming_back_replays_the_output_and_keeps_the_same_shell(server: Server) -> None:
    session_id = server.new_session(FakeProvider([]))
    ws = terminal(server, session_id)
    try:
        first = Screen(ws)
        first.control("started")
        pid = pid_of(first, 1)
        first.run("echo HELLO$((40+2))", 2)
    finally:
        ws.__exit__(None, None, None)  # only detaches

    again = terminal(server, session_id)
    other = terminal(server, session_id)  # two pages at once
    try:
        second, third = Screen(again), Screen(other)
        second.control("started")
        third.control("started")
        replayed = second.until(b"HELLO42")
        same = pid_of(second, 3)
        third.until(b"M4K")  # what one page typed, every page sees
    finally:
        again.__exit__(None, None, None)
        other.__exit__(None, None, None)

    assert "HELLO42" in replayed and same == pid


def test_restarting_gives_a_fresh_shell(server: Server) -> None:
    session_id = server.new_session(FakeProvider([]))
    ws = terminal(server, session_id)
    try:
        screen = Screen(ws)
        screen.control("started")
        before = pid_of(screen, 1)
        ws.send_json({"type": "restart"})
        screen.control("started")
        after = pid_of(screen, 2)
    finally:
        ws.__exit__(None, None, None)

    assert after != before
    assert process_gone(before)


def test_a_shell_that_exits_says_so_and_the_next_page_gets_a_new_one(server: Server) -> None:
    session_id = server.new_session(FakeProvider([]))
    ws = terminal(server, session_id)
    try:
        screen = Screen(ws)
        screen.control("started")
        before = pid_of(screen, 1)
        ws.send_bytes(b"exit 7\n")
        ended = screen.control("exit")
    finally:
        ws.__exit__(None, None, None)
    ws = terminal(server, session_id)
    try:
        screen = Screen(ws)
        screen.control("started")
        after = pid_of(screen, 2)
    finally:
        ws.__exit__(None, None, None)

    assert ended == {"type": "exit", "code": 7}
    assert after != before


def test_closing_the_session_stops_its_shell(server: Server) -> None:
    session_id = server.new_session(FakeProvider([]))
    ws = terminal(server, session_id)
    try:
        screen = Screen(ws)
        screen.control("started")
        pid = pid_of(screen, 1)
        closed = server.client.delete(f"/api/sessions/{session_id}", headers=AUTH)
        assert closed.status_code == 204
        ended = screen.control("exit")
    finally:
        ws.__exit__(None, None, None)

    assert ended["type"] == "exit"
    assert process_gone(pid)


def refused(server: Any, session_id: str, token: str = TOKEN) -> tuple[int, str]:
    with server.client.websocket_connect(f"/api/sessions/{session_id}/terminal") as ws:
        ws.send_json({"type": "auth", "token": token})
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    return closed.value.code, closed.value.reason


def test_a_terminal_is_refused_for_a_chat_the_demo_and_a_wrong_token(server: Server) -> None:
    server.scripts.append(FakeProvider([]))
    chat = server.client.post("/api/sessions", json={"chat": True}, headers=AUTH).json()
    demo = server.client.post("/api/sessions", json={"demo": True}, headers=AUTH).json()
    session_id = server.new_session(FakeProvider([]))

    assert refused(server, chat["id"])[0] == 4403
    assert refused(server, demo["id"])[0] == 4403
    assert demo["terminal"] is False
    assert refused(server, session_id, token="wrong")[0] == 4401
    assert refused(server, "20990101-000000-none")[0] == 4404


def test_a_server_with_terminals_off_refuses_them(tmp_path: Path) -> None:
    (tmp_path / "ws").mkdir()
    settings = ServerSettings(
        config=Config(home=tmp_path / "home", subagents=False),
        env={},
        token=TOKEN,
        make_provider=lambda config, model: FakeProvider([]),
        terminal=False,
    )
    with TestClient(create_app(settings)) as client:
        body = {"workspace": str(tmp_path / "ws")}
        status = client.post("/api/sessions", json=body, headers=AUTH).json()
        code, reason = refused(type("S", (), {"client": client})(), status["id"])
        found = client.get(f"/api/sessions/{status['id']}/environment", headers=AUTH).json()

    assert (code, reason) == (4403, "Terminals are off for this server.")
    assert status["terminal"] is False and found["terminal"] is False


def test_the_shell_gets_colors_and_its_session_but_not_zwans_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setenv("PYTHONUTF8", "1")
    monkeypatch.delenv("LANG", raising=False)

    env = shell_env("s1")

    assert env["TERM"] == "xterm-256color" and env["COLORTERM"] == "truecolor"
    assert env["ZWANS_SESSION"] == "s1" and env["LANG"] == "en_US.UTF-8"
    assert "ANTHROPIC_API_KEY" not in env and "PYTHONUTF8" not in env
    assert (clamp(0, 80), clamp(10_000, 80), clamp("x", 80), clamp(True, 80)) == (1, 500, 80, 80)


def test_a_terminal_past_the_servers_limit_is_refused(server: Server) -> None:
    session_id = server.new_session(FakeProvider([]))
    app: Any = server.client.app
    app.state.hub.terminals.limit = 0  # as if every one were taken

    assert refused(server, session_id) == (4429, "Too many terminals are open.")


@pytest.mark.parametrize(
    ("host", "asked", "allowed"),
    [("127.0.0.1", None, True), ("0.0.0.0", None, False), ("0.0.0.0", True, True)],
)
def test_serve_allows_terminals_on_this_machine_only_unless_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: str, asked: bool | None, allowed: bool
) -> None:
    import uvicorn

    from zwans.cli import serve

    apps: list[Any] = []
    config = Config(home=tmp_path / "home")
    monkeypatch.setattr(serve, "load_settings", lambda: (config, {}))
    monkeypatch.setattr(uvicorn, "run", lambda app, **_: apps.append(app))

    serve.serve(port=1, host=host, reports=tmp_path, web=tmp_path, terminal=asked)

    assert (apps[0].state.hub.terminals is not None) is allowed


def test_a_restart_asked_as_the_session_closes_starts_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SHELL", "/bin/sh")
    terminals = Terminals()

    async def scenario() -> tuple[bool, bool]:
        terminal = terminals.get("s1", tmp_path)
        await terminal.ensure_started(terminals.has_room)
        closing = asyncio.create_task(terminals.close("s1"))
        await asyncio.sleep(0)  # the close holds the lock; the restart waits behind it
        restarted = await terminal.restart(terminals.has_room)
        await closing
        return restarted, terminal.running

    restarted, running = asyncio.run(scenario())
    assert (restarted, running) == (False, False)
    assert "s1" not in terminals.by_session


# -- a command the page puts at the prompt


def telling_shells() -> list[str]:
    """The shells here that say when they're ready: zsh, and bash since 5.1."""
    found = [shell for name in ("zsh", "bash") if (shell := shutil.which(name))]
    old = b"version 3."  # macOS's own bash
    return [
        shell
        for shell in found
        if old not in subprocess.run([shell, "--version"], capture_output=True).stdout
    ]


@pytest.fixture(params=telling_shells())
def placing(request: Any, server: Server, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """A terminal on such a shell at its first prompt, and a way to place a command there."""
    monkeypatch.setenv("SHELL", request.param)
    (tmp_path / ".zshrc").write_text("PS1='ready$ '\n")
    (tmp_path / ".bash_profile").write_text("PS1='ready$ '\n")
    session_id = server.new_session(FakeProvider([]))
    ws = terminal(server, session_id)
    screen = Screen(ws)
    screen.control("started")

    def place(text: object, patience: float = 5.0) -> str | None:
        end = time.monotonic() + patience
        while True:
            ws.send_text(json.dumps({"type": "type", "text": text}))
            reply = screen.control("typed")
            problem: str | None = reply["problem"]
            if problem is None or not reply["busy"] or time.monotonic() > end:
                return problem
            time.sleep(0.1)

    screen.run("true", 1)
    yield screen, place
    ws.__exit__(None, None, None)


def keys(screen: Screen, text: str, wait: float = 0.4) -> None:
    screen.ws.send_bytes(text.encode())
    time.sleep(wait)


def test_a_command_from_the_page_waits_at_the_prompt_for_return(placing: Any) -> None:
    screen, place = placing
    assert place("echo ty$((40+2))ped") is None
    time.sleep(0.5)
    keys(screen, "\r")
    printed = screen.until(b"ty42ped")
    assert "$((40+2))" in printed  # shown first, and it took Return to run it


@pytest.mark.parametrize("busy", ["read x", "sleep 20", "exec cat"])
def test_nothing_is_placed_while_something_else_would_get_it(placing: Any, busy: str) -> None:
    # `read` is the shell's own, and `exec` makes the program the shell: which program holds
    # the terminal can't tell either from a prompt.
    screen, place = placing
    keys(screen, f"{busy}\r")
    assert "busy" in str(place("yes please", patience=0.3))


def test_nothing_is_added_to_a_line_someone_began(placing: Any) -> None:
    screen, place = placing
    keys(screen, "rm -rf ")
    assert "already" in str(place("./build", patience=0.3))
    keys(screen, "\x03")
    assert place("echo one") is None
    assert "already" in str(place("echo two", patience=0.3))  # nor to one placed before
    keys(screen, "\x03")
    keys(screen, "echo 'open\r")  # the rest of a string is wanted now
    assert "already" in str(place("echo in", patience=0.3))


def test_a_placed_command_is_text_whatever_its_letters_mean(placing: Any) -> None:
    screen, place = placing
    keys(screen, "bindkey -v 2>/dev/null || set -o vi\r")
    keys(screen, "\x1b")  # vi's command mode, where letters are orders
    assert "already" in str(place("kkvZZ", patience=0.3))
    keys(screen, "\x03")
    # An empty prompt, but bash is still in command mode there, where a paste isn't text.
    assert "command mode" in str(place("kkvZZ", patience=0.3))
    keys(screen, "\r")
    assert place("vim$((1+1)) notes") is None
    keys(screen, "\r")
    assert "vim2" in screen.until(b"vim2")


def test_whats_hidden_in_a_command_keeps_it_out(placing: Any) -> None:
    _, place = placing
    hidden = ("echo a\recho b", "echo \u202egnp.exe", "a\u3164b", "a\u00a0b", "a\ufe0fb", "", 7)
    assert all(place(text) for text in hidden)


def test_a_shell_that_never_says_its_ready_is_left_alone(server: Server) -> None:
    prompt = Prompt()
    assert not prompt.speaks and not prompt.ready
    prompt.printed(b"$ ")
    assert not prompt.speaks


def test_an_esc_counts_until_return_but_an_arrow_or_an_editors_doesnt() -> None:
    prompt = Prompt()
    prompt.printed(b"\x1b[?2004h$ ")
    for harmless in (b"\x1b[A", b"\x1bOB", b"\x1b[200~ls\x1b[201~", b"\x1b[I"):
        prompt.pressed(harmless)
        assert not prompt.orders, harmless
    prompt.pressed(b"\x1b")
    prompt.pressed(b"\x03")
    assert prompt.orders
    prompt.pressed(b"\r")
    assert not prompt.orders
    prompt.pressed(b"\x1bb")  # Alt and a letter is an Esc and an order, in vi mode
    assert prompt.orders
    prompt.pressed(b"\x1b\r")
    assert not prompt.orders
    prompt.printed(b"\x1b[?2004l\x1b[?1049h")
    prompt.pressed(b"\x1bZZ")
    assert not prompt.orders


def test_a_prompts_signals_are_read_across_pieces_and_an_editor_isnt_one() -> None:
    prompt = Prompt()
    for piece in (b"\x1b[?20", b"04h$ "):
        prompt.printed(piece)
    assert prompt.ready and not prompt.typed
    prompt.pressed(b"\x1b[?1;2c")  # the terminal's own answer, not a key
    assert not prompt.typed
    prompt.pressed(b"vim\r")
    prompt.printed(b"\x1b[?2004l\x1b[?1049h\x1b[?2004h")
    assert not prompt.ready
    prompt.pressed(b"ls")  # ahead of the next prompt
    prompt.printed(b"\x1b[?1049l\x1b[?2004l\x1b[?2004h")
    assert prompt.ready and prompt.typed
