"""The session's own agent: an agent type chosen with /agent or --agent (primary.py)."""

import asyncio
from pathlib import Path

import pytest
from test_cli_input import opened_session
from test_planning import texts
from test_policy import decide, permissions
from test_server import Server, connect, handshake, say, until, write

from zwans import primary
from zwans.cli.commands import Commands
from zwans.config import ConfigError
from zwans.events import AgentChanged, Event, PermissionDenied, TurnStarted
from zwans.ext.agents import AgentType, load_agent
from zwans.policy.rules import Decision
from zwans.providers.fake import FakeProvider
from zwans.runtime import choose_agent
from zwans.session import Session
from zwans.tools.base import ToolContext
from zwans.tools.bash import BashTool
from zwans.tools.edit import EditTool
from zwans.tools.read import ReadTool
from zwans.tools.write import WriteTool

REVIEWER = AgentType(
    name="reviewer",
    description="Reviews a change for bugs.",
    instructions="Report each bug as path:line.",
    path=Path("reviewer.md"),
    tools=("Read", "Grep"),
    permissions="read-only",
)


def agent_file(folder: Path, name: str, front: str, body: str = "Do it well.") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.md"
    path.write_text(f"---\n{front}\n---\n{body}\n", encoding="utf-8")
    return path


def test_an_agent_file_says_where_it_can_be_used_and_how_strict_it_is(tmp_path: Path) -> None:
    docs = load_agent(
        agent_file(tmp_path, "docs", "description: Writes docs.\nmode: primary\npermissions: ask")
    )
    helper = load_agent(agent_file(tmp_path, "helper", "description: Helps.\nmode: subagent"))
    plain = load_agent(agent_file(tmp_path, "plain", "description: Plain.\npermissions: lots"))
    assert docs and helper and plain
    assert (docs.mode, docs.permissions, docs.primary, docs.subagent) == (
        "primary",
        "ask",
        True,
        False,
    )
    assert (helper.primary, helper.subagent) == (False, True)
    assert (plain.mode, plain.permissions) == ("all", None)  # unknown words are ignored


def test_an_agent_limits_tools_and_can_only_tighten_the_mode(tmp_path: Path) -> None:
    perms = permissions(tmp_path, "auto")
    perms.agent_tools, perms.agent_mode, perms.agent_name = frozenset({"Read", "Bash"}), "ask", "x"

    assert perms.mode == "ask"
    assert decide(perms, ReadTool(), path="a.py") == Decision.ALLOW
    assert decide(perms, BashTool(), command="pytest") == Decision.ASK  # auto would allow it
    refused = perms.check(EditTool(), {"path": "a.py"})
    assert refused.decision == Decision.DENY
    assert refused.reason == "The x agent doesn't use Edit; the user can switch agents with /agent"

    strict = permissions(tmp_path, "read-only")
    strict.agent_mode, strict.agent_name = "auto", "x"
    assert strict.mode == "read-only"  # an agent never loosens the policy
    assert decide(strict, BashTool(), command="pytest") == Decision.DENY
    perms.agent_mode = "read-only"
    reason = perms.check(BashTool(), {"command": "pytest"}).reason
    assert reason.endswith("the x agent works in read-only mode")


def test_each_message_carries_the_agents_note_and_switching_off_says_so_once(
    ctx: ToolContext, tmp_path: Path
) -> None:
    provider = FakeProvider([write("a.txt", "x"), say("Found nothing."), say("Ok."), say("Ok.")])
    seen: list[Event] = []
    session = Session(
        provider,
        [ReadTool(), WriteTool()],
        ctx,
        "S",
        listeners=[seen.append],
        permissions=permissions(tmp_path, "auto"),
    )

    async def go() -> None:
        assert session.set_agent(REVIEWER) and not session.set_agent(REVIEWER)
        await session.send("Review it")
        assert session.set_agent(None) and not session.set_agent(None)
        await session.send("Now fix it")
        await session.send("Thanks")

    asyncio.run(go())

    reviewed, fixed, thanked = (provider.requests[i][-1] for i in (0, 2, 3))
    assert texts(reviewed) == ["Review it", primary.note(REVIEWER)]
    assert primary.note(REVIEWER) == (
        "<agent>\nYou are working as the reviewer agent: Reviews a change for bugs. Use only "
        "these tools: Read, Grep.\n\nReport each bug as path:line.\n</agent>"
    )
    assert texts(fixed) == ["Now fix it", primary.ended("reviewer")]
    assert texts(thanked) == ["Thanks"]
    assert [e.prompt for e in seen if isinstance(e, TurnStarted)] == [
        "Review it",
        "Now fix it",
        "Thanks",
    ]  # the notes never show as what the user said
    denied = [e for e in seen if isinstance(e, PermissionDenied)]
    assert len(denied) == 1 and "reviewer agent doesn't use Write" in denied[0].reason
    assert not (tmp_path / "a.txt").exists()
    assert [e.name for e in seen if isinstance(e, AgentChanged)] == ["reviewer", None]
    assert session.permissions is not None and session.permissions.agent_tools is None


def test_an_agents_model_lasts_while_its_on(ctx: ToolContext, tmp_path: Path) -> None:
    provider = FakeProvider([])
    provider.model = "claude-opus-5-5"
    cheap = AgentType("quick", "Quick.", "", Path("q.md"), model="claude-haiku-5-5")
    session = Session(provider, [], ctx, "S", listeners=[], permissions=permissions(tmp_path))

    session.set_agent(cheap)
    assert provider.model == "claude-haiku-5-5"
    session.set_agent(REVIEWER)  # no model of its own: back to the session's
    assert provider.model == "claude-opus-5-5"
    session.set_agent(cheap)
    session.set_agent(None)
    assert provider.model == "claude-opus-5-5"


def test_an_agent_needs_checked_calls(ctx: ToolContext) -> None:
    session = Session(FakeProvider([]), [], ctx, "S", listeners=[])
    with pytest.raises(ValueError, match="needs a session whose tool calls are checked"):
        session.set_agent(REVIEWER)


def test_choosing_an_agent_by_name_and_the_task_tool_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = tmp_path / "project"
    agents = workspace / ".zwans" / "agents"
    agent_file(agents, "docs", "description: Writes the docs.\nmode: primary\ntools: Read, Write")
    agent_file(agents, "helper", "description: Helps the main agent.\nmode: subagent")
    opened = opened_session(tmp_path, workspace, [])
    commands = Commands(opened)

    task = next(tool for tool in opened.session.tools if tool.name == "Task")
    assert "helper" in task.agents and "docs" not in task.agents  # type: ignore[attr-defined]
    assert "coder" not in [a.name for a in opened.agents if a.primary]  # mode: subagent

    with pytest.raises(ConfigError, match="only for subagents"):
        choose_agent(opened, "helper")
    with pytest.raises(
        ConfigError, match=r"called nope\. The ones there are: docs, explore, reviewer\.$"
    ):
        choose_agent(opened, "nope")

    async def go() -> None:
        await commands.run("/agent")
        await commands.run("/agent docs")
        assert opened.session.agent is not None and opened.session.agent.name == "docs"
        await commands.run("/agent")
        await commands.run("/agent off")
        assert opened.session.agent is None

    asyncio.run(go())
    out = capsys.readouterr().out
    assert "  docs: Writes the docs." in out
    assert "* docs: Writes the docs." in out
    assert "helper" not in out
    assert "Working as the docs agent (tools Read, Write). /agent off goes back." in out
    assert "No agent: back to working as Zwans itself." in out
    asyncio.run(opened.close())


def test_switching_agents_over_the_websocket(tmp_path: Path) -> None:
    server = Server(tmp_path)
    agent_file(
        server.workspace / ".zwans" / "agents",
        "auditor",
        "description: Audits.\nmode: primary\npermissions: read-only",
    )
    provider = FakeProvider([write("a.txt", "1"), say("Audited.")])
    with server.client:
        session_id = server.new_session(provider)
        with connect(server, session_id) as ws:
            status, _ = handshake(ws)
            ws.send_json({"type": "agent", "name": "nope"})
            refused = until(ws, "server_error")[-1]
            ws.send_json({"type": "agent", "name": "auditor"})
            chosen = until(ws, "status")[-1]
            ws.send_json({"type": "prompt", "text": "Audit it"})
            done = until(ws, "turn_ended")
            ws.send_json({"type": "agent", "name": None})
            final = until(ws, "status")[-1]
            while final["agent"] is not None:  # one sent as the turn ended may come first
                final = until(ws, "status")[-1]

    assert status["agent"] is None
    assert {"name": "auditor", "description": "Audits."} in status["agents"]
    assert "no agent type called nope" in refused["message"]
    assert chosen["agent"] == "auditor"
    assert any(m["type"] == "permission_denied" for m in done)
    assert not (server.workspace / "a.txt").exists()
    assert final["agent"] is None
