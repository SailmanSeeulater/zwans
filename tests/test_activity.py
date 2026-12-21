"""The web UI's activity panel: where a session runs (GET .../environment), what its commands
print while they run, and its background jobs, which the person can stop."""

import asyncio
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from helpers import needs_bash
from test_job_notes import background, call, notes, say
from test_server import AUTH, TOKEN, Server, connect, handshake, until

from zwans.config import McpServerConfig
from zwans.executor.background import BackgroundJobs
from zwans.executor.local import LocalExecutor
from zwans.providers.fake import FakeProvider
from zwans.server import activity
from zwans.server.activity import Stream
from zwans.tools.base import ToolContext
from zwans.tools.bash import BashOutputInput, BashOutputTool

pytestmark = [
    needs_bash,
    pytest.mark.skipif(sys.platform == "win32", reason="the shell commands are POSIX"),
]

FAKE_MCP = Path(__file__).parent / "fake_mcp_server.py"


@pytest.fixture
def server(tmp_path: Path) -> Any:
    s = Server(tmp_path)
    with s.client:
        yield s


def environment(server: Server, session_id: str) -> dict[str, Any]:
    response = server.client.get(f"/api/sessions/{session_id}/environment", headers=AUTH)
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()
    return found


def test_the_environment_of_a_folder_that_isnt_a_git_repository(server: Server) -> None:
    session_id = server.new_session(FakeProvider([]))

    found = environment(server, session_id)

    assert found["workspace"] == str(server.workspace.resolve())
    assert (found["chat"], found["demo"], found["git"]) == (False, False, None)
    assert found["executor"]["name"] == "local"
    assert found["executor"]["network"] == "full" and found["executor"]["sealed"] is False
    assert found["executor"]["label"].endswith(", no sandbox")
    assert found["mode"] == "auto" and found["model"] and found["terminal"] is True
    tools = {tool["name"]: tool["deferred"] for tool in found["tools"]}
    assert tools["Bash"] is False and tools["Read"] is False
    assert any(tools.values())  # the rest wait to be loaded on demand
    assert found["mcp"] == []


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_the_environment_of_a_git_repository_names_its_branch(server: Server) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=server.workspace, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    (server.workspace / "a.txt").write_text("a\n")
    git("add", "a.txt")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "first")
    git("checkout", "-qb", "feature")
    session_id = server.new_session(FakeProvider([]))

    assert environment(server, session_id)["git"] == {"branch": "feature", "base": "main"}


def test_the_environment_of_a_chat(server: Server) -> None:
    server.scripts.append(FakeProvider([]))
    created = server.client.post("/api/sessions", json={"chat": True}, headers=AUTH).json()

    found = environment(server, created["id"])

    assert (found["chat"], found["git"], found["terminal"]) == (True, None, False)
    assert found["executor"] == {
        "name": "local",
        "sealed": False,
        "network": "n/a",
        "label": "No commands (chat)",
    }
    assert created["terminal"] is False  # the status says so too


def test_the_environment_lists_mcp_servers_and_why_one_didnt_start(tmp_path: Path) -> None:
    servers = {
        "fake": McpServerConfig(command=sys.executable, args=[str(FAKE_MCP)]),
        "gone": McpServerConfig(command=str(tmp_path / "no-such-program")),
    }
    server = Server(tmp_path, mcp_servers=servers)
    with server.client:
        found = environment(server, server.new_session(FakeProvider([])))
        missing = server.client.get("/api/sessions/nope/environment", headers=AUTH)

    by_name = {entry["name"]: entry for entry in found["mcp"]}
    assert by_name["fake"]["started"] is True and by_name["fake"]["problem"] is None
    assert by_name["fake"]["tools"]
    assert by_name["gone"]["started"] is False and by_name["gone"]["problem"]
    assert by_name["gone"]["tools"] == []
    assert missing.status_code == 404


def test_a_commands_output_streams_before_its_result(server: Server) -> None:
    command = "echo one; sleep 0.6; echo two"
    script = [call("Bash", "c1", command=command), say("Done.")]
    session_id = server.new_session(FakeProvider(script))

    with connect(server, session_id) as ws:
        handshake(ws)
        ws.send_json({"type": "prompt", "text": "Run it."})
        messages = until(ws, "turn_ended")

    kinds = [m["type"] for m in messages]
    outputs = [m for m in messages if m["type"] == "command_output"]
    done = next(m for m in messages if m["type"] == "command_done")
    result = kinds.index("tool_result")
    assert all(m["call_id"] == "c1" and m["command"] == command for m in outputs)
    # Two messages, as it printed them, a pause apart: it was sent as it ran.
    assert [m["text"] for m in outputs] == ["one\n", "two\n"]
    assert kinds.index("command_output") < kinds.index("command_done") < result
    assert done == {"type": "command_done", "call_id": "c1", "exit_code": 0, "timed_out": False}


def test_a_commands_output_isnt_kept_in_the_session(server: Server) -> None:
    script = [call("Bash", "c1", command="echo hello"), say("Done.")]
    session_id = server.new_session(FakeProvider(script))
    with connect(server, session_id) as ws:
        handshake(ws)
        ws.send_json({"type": "prompt", "text": "Run it."})
        until(ws, "turn_ended")

    with connect(server, session_id) as ws:
        _, backlog = handshake(ws)

    kinds = {event["type"] for event in backlog}
    assert "tool_result" in kinds and not kinds & {"command_output", "command_done"}


def wait_for(ws: Any, test: Any) -> dict[str, Any]:
    """The first message that passes `test`; until() for messages of one kind with more to it."""
    while True:
        message: dict[str, Any] = ws.receive_json()
        if test(message):
            return message


def until_both(ws: Any, first: str, second: str) -> list[dict[str, Any]]:
    """Messages until one of each kind has come, in whichever order."""
    seen: list[dict[str, Any]] = []
    while not {first, second} <= {m["type"] for m in seen}:
        seen.append(ws.receive_json())
    return seen


def job_status(message: dict[str, Any], job: str = "bg1") -> dict[str, Any] | None:
    if message["type"] != "status":
        return None
    return next((j for j in message["jobs"] if j["id"] == job), None)


def test_jobs_show_in_the_status_and_the_person_can_stop_one(server: Server) -> None:
    provider = FakeProvider([background("echo started; sleep 30"), say("Started."), say("Ok.")])
    session_id = server.new_session(provider)

    with connect(server, session_id) as ws:
        status, _ = handshake(ws)
        assert status["jobs"] == []
        ws.send_json({"type": "prompt", "text": "Start it."})
        running = wait_for(ws, lambda m: job_status(m) is not None)
        printed = next(m for m in until_both(ws, "job_output", "turn_ended") if "job" in m)
        ws.send_json({"type": "job_stop", "job": "bg1"})
        stopped = wait_for(ws, lambda m: (job_status(m) or {}).get("stopped") is True)
        time.sleep(0.5)  # stopping it mustn't start a turn
        calls = len(provider.requests)
        ws.send_json({"type": "job_stop", "job": "bg9"})
        unknown = wait_for(ws, lambda m: m["type"] == "server_error")
        ws.send_json({"type": "prompt", "text": "And?"})
        until(ws, "turn_ended")

    job = job_status(running)
    assert job is not None and job["command"] == "echo started; sleep 30"
    assert job["running"] is True and job["owner"] == "" and job["exit_code"] is None
    assert printed == {"type": "job_output", "job": "bg1", "text": "started\n", "replace": False}
    over = job_status(stopped)
    assert over is not None and over["running"] is False and over["left_running"] is False
    assert over["seconds"] < 30
    assert calls == 2
    assert "bg9" in unknown["message"]
    told = notes(provider.requests[2][-1])
    assert len(told) == 1 and "The user stopped background job bg1" in told[0]


def test_a_client_that_connects_late_gets_the_end_of_each_jobs_output(server: Server) -> None:
    provider = FakeProvider([background("echo hello; sleep 30"), say("Started.")])
    session_id = server.new_session(provider)
    with connect(server, session_id) as ws:
        handshake(ws)
        ws.send_json({"type": "prompt", "text": "Start it."})
        until_both(ws, "job_output", "turn_ended")

    with connect(server, session_id) as ws:
        ws.send_json({"type": "auth", "token": TOKEN})
        first = [ws.receive_json() for _ in range(3)]

    assert [m["type"] for m in first] == ["status", "job_output", "backlog"]
    assert first[1] == {"type": "job_output", "job": "bg1", "text": "hello\n", "replace": True}


def test_a_character_split_between_pieces_of_output_stays_whole() -> None:
    sent: list[str] = []

    async def go() -> None:
        stream = Stream(sent.append)
        stream.feed("é".encode()[:1])
        assert stream.held == 1
        stream.feed("é".encode()[1:] + b"!")
        await asyncio.sleep(activity.INTERVAL * 2)
        stream.feed(b"\xff")
        stream.flush(final=True)

    asyncio.run(go())

    assert sent == ["é!", "\ufffd"]


def test_output_faster_than_it_can_be_sent_is_coalesced_and_cut() -> None:
    sent: list[str] = []

    async def go() -> None:
        stream = Stream(sent.append)
        for _ in range(50):
            stream.feed(b"x" * 1000)
        await asyncio.sleep(activity.INTERVAL * 2)

    asyncio.run(go())

    assert len(sent) == 1
    assert sent[0].startswith("[... 34,000 characters skipped ...]\n")
    assert sent[0].endswith("x" * activity.MAX_TEXT)


def test_bash_output_says_the_person_stopped_a_job_it_was_waiting_on(tmp_path: Path) -> None:
    # BashOutput counts a finished job as told, so what it says must carry the reason.
    async def scenario() -> str:
        executor = LocalExecutor(tmp_path)
        jobs = BackgroundJobs(executor)
        job = await jobs.start("sleep 30")
        ctx = ToolContext(executor=executor, jobs=jobs)
        waiting = asyncio.create_task(
            BashOutputTool().run(BashOutputInput(job_id=job.id, wait=20), ctx)
        )
        await asyncio.sleep(0.3)
        await jobs.kill(job, by_person=True)
        said = (await waiting).content
        await jobs.close()
        return said

    assert "bg1 was stopped by the user" in asyncio.run(scenario())
