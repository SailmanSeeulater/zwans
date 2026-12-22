"""The person's terminal in the web UI: their own shell, in the session's folder, kept while
the session is open (server/terminal.py)."""

import asyncio
import json
import re
import sys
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
from zwans.server.terminal import Terminals, clamp, shell_env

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

    def run(self, command: str, number: int) -> str:
        """Type a command, then wait for a mark only its output has: the mark as typed is
        `M$((n+1))`, which the shell echoes back as it was typed, and prints as `M<n+1>`.
        Returns what the shell printed after the mark it echoed."""
        self.ws.send_bytes(f"{command}; echo M$(({number}+1))K\n".encode())
        return self.until(f"M{number + 1}K".encode())

    def until(self, mark: bytes) -> str:
        start = len(self.output)
        while mark not in self.output[start:]:
            message = self.ws.receive()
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
            message = self.ws.receive()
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


def test_a_command_from_the_page_waits_at_the_prompt_for_return(server: Server) -> None:
    session_id = server.new_session(FakeProvider([]))
    ws = terminal(server, session_id)
    try:
        screen = Screen(ws)
        screen.control("started")
        screen.run("echo ready$((0))", 1)
        ws.send_text(json.dumps({"type": "type", "text": "echo ty$((40+2))ped"}))
        typed = screen.control("typed")
        shown = screen.until(b"ped")
        ws.send_bytes(b"\r")
        ran = screen.until(b"ty42ped")
        refused = []
        for text in ("echo a\recho b", "echo \u202egnp.exe", "", 7):
            ws.send_text(json.dumps({"type": "type", "text": text}))
            refused.append(screen.control("typed")["problem"])
        ws.send_bytes(b"sleep 30\r")
        time.sleep(0.5)
        ws.send_text(json.dumps({"type": "type", "text": "echo no"}))
        busy = screen.control("typed")["problem"]
    finally:
        ws.__exit__(None, None, None)

    assert typed["problem"] is None
    assert "ty42ped" not in shown and "ty42ped" in ran  # only Return ran it
    assert all(refused)
    assert "program is running" in busy
