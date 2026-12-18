import asyncio
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("langgraph")  # optional: zwans[langgraph]

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from zwans.config import Config
from zwans.graphs import Settings, ZwansError, ZwansState, agent, node, work
from zwans.loop import user_text
from zwans.messages import TextBlock, ToolUseBlock
from zwans.providers.base import ModelResponse, Provider
from zwans.providers.fake import FakeProvider
from zwans.store import SessionStore


def say(text: str) -> ModelResponse:
    return ModelResponse(content=[TextBlock(text=text)], stop_reason="end_turn")


def write(path: str, content: str) -> ModelResponse:
    call = ToolUseBlock(id="w1", name="Write", input={"path": path, "content": content})
    return ModelResponse(content=[call], stop_reason="tool_use")


class Models:
    """A scripted model for each session a graph opens, in order, kept to look at after."""

    def __init__(self, *scripts: list[ModelResponse]) -> None:
        self.scripts = list(scripts)
        self.opened: list[FakeProvider] = []

    def __call__(self, config: Config, model: str) -> Provider:
        self.opened.append(FakeProvider(self.scripts.pop(0)))
        return self.opened[-1]


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    return root


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Config(home=tmp_path / "home"), {}


def thread(name: str) -> RunnableConfig:
    return {"configurable": {"thread_id": name}}


def one_node_graph(step: Any) -> Any:
    builder = StateGraph(ZwansState)
    builder.add_node("code", step)
    builder.add_edge(START, "code")
    builder.add_edge("code", END)
    return builder.compile(checkpointer=InMemorySaver())


def ask(text: str) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": text}]}


def test_a_node_gives_zwans_the_last_message_and_adds_its_reply(
    workspace: Path, settings: Settings
) -> None:
    models = Models([write("notes.md", "hi"), say("Wrote notes.md.")])
    graph = one_node_graph(node(workspace, mode="auto", settings=settings, make_provider=models))

    state = asyncio.run(graph.ainvoke(ask("Write a note."), thread("t1")))

    assert (workspace / "notes.md").read_text() == "hi"
    assert user_text(models.opened[0].requests[0][0]) == "Write a note."
    reply = state["messages"][-1]
    assert isinstance(reply, AIMessage) and reply.name == "zwans"
    assert reply.content == "Wrote notes.md."
    assert reply.response_metadata["stop_reason"] == "end_turn"
    store = SessionStore(settings[0].home / "sessions.db")
    saved = store.get(state["zwans_session"])  # an ordinary Zwans session, to resume by hand
    store.close()
    assert saved.turns == 1 and Path(saved.workspace) == workspace.resolve()


def test_a_thread_keeps_to_one_zwans_session_and_another_thread_gets_its_own(
    workspace: Path, settings: Settings
) -> None:
    models = Models([say("One.")], [say("Two.")], [say("Other.")])
    graph = one_node_graph(node(workspace, settings=settings, make_provider=models))

    async def go() -> tuple[Any, Any, Any]:
        first = await graph.ainvoke(ask("First."), thread("t1"))
        second = await graph.ainvoke(ask("Second."), thread("t1"))
        other = await graph.ainvoke(ask("Elsewhere."), thread("t2"))
        return first, second, other

    first, second, other = asyncio.run(go())

    assert second["zwans_session"] == first["zwans_session"]
    carried_on = [user_text(m) for m in models.opened[1].requests[0] if m.role == "user"]
    assert carried_on == ["First.", "Second."]  # Zwans remembers the thread's earlier turn
    assert other["zwans_session"] != first["zwans_session"]
    assert [user_text(m) for m in models.opened[2].requests[0]] == ["Elsewhere."]


def test_with_no_one_to_ask_a_change_is_refused_unless_the_mode_is_auto(
    workspace: Path, settings: Settings
) -> None:
    models = Models([write("notes.md", "hi"), say("I couldn't write it.")])
    graph = one_node_graph(node(workspace, settings=settings, make_provider=models))

    asyncio.run(graph.ainvoke(ask("Write a note."), thread("t1")))

    assert not (workspace / "notes.md").exists()


def test_the_prompt_can_be_built_from_the_state(workspace: Path, settings: Settings) -> None:
    models = Models([say("Done.")])

    def from_state(state: Any) -> str:
        return f"Carry out this plan: {state['messages'][-1].text}"

    step = node(workspace, prompt=from_state, settings=settings, make_provider=models)

    asyncio.run(one_node_graph(step).ainvoke(ask("rename foo to bar"), thread("t1")))

    sent = user_text(models.opened[0].requests[0][0])
    assert sent == "Carry out this plan: rename foo to bar"


def test_a_step_can_wait_for_approval_before_zwans_changes_anything(
    workspace: Path, settings: Settings
) -> None:
    models = Models([write("notes.md", "hi"), say("Wrote it.")])

    def approval(state: ZwansState) -> dict[str, Any]:
        if not interrupt({"approve": state["messages"][-1].text}):
            raise ZwansError("Not approved.")
        return {}

    builder = StateGraph(ZwansState)
    builder.add_node("approval", approval)
    builder.add_node("code", node(workspace, mode="auto", settings=settings, make_provider=models))
    builder.add_edge(START, "approval")
    builder.add_edge("approval", "code")
    builder.add_edge("code", END)
    graph: Any = builder.compile(checkpointer=InMemorySaver())

    async def go() -> tuple[Any, Any]:
        paused = await graph.ainvoke(ask("Write a note."), thread("t1"))
        assert not (workspace / "notes.md").exists() and models.opened == []
        return paused, await graph.ainvoke(Command(resume=True), thread("t1"))

    paused, done = asyncio.run(go())

    assert paused["__interrupt__"][0].value == {"approve": "Write a note."}
    assert (workspace / "notes.md").read_text() == "hi"
    assert done["messages"][-1].content == "Wrote it."


def test_zwanss_events_go_to_the_custom_stream(workspace: Path, settings: Settings) -> None:
    models = Models([write("notes.md", "hi"), say("Wrote it.")])
    graph = one_node_graph(node(workspace, mode="auto", settings=settings, make_provider=models))

    async def go() -> list[str]:
        stream = graph.astream(ask("Write a note."), thread("t1"), stream_mode="custom")
        return [chunk["zwans"]["type"] async for chunk in stream]

    seen = asyncio.run(go())

    assert seen[0] == "turn_started" and seen[-1] == "turn_ended"
    assert "tool_call_requested" in seen and "tool_result" in seen


def test_an_agent_is_a_workflow_that_keeps_its_session_with_a_checkpointer(
    workspace: Path, settings: Settings
) -> None:
    models = Models([say("One.")], [say("Two.")], [say("Three.")], [say("Four.")])
    kept = agent(workspace, checkpointer=InMemorySaver(), settings=settings, make_provider=models)
    fresh = agent(workspace, settings=settings, make_provider=models)

    async def go() -> list[Any]:
        return [
            await kept.ainvoke("First.", thread("t1")),
            await kept.ainvoke("Second.", thread("t1")),
            await fresh.ainvoke("Third."),
            await fresh.ainvoke("Fourth."),
        ]

    assert asyncio.run(go()) == ["One.", "Two.", "Three.", "Four."]
    asked = [[user_text(m) for m in p.requests[0] if m.role == "user"] for p in models.opened]
    assert asked == [["First."], ["First.", "Second."], ["Third."], ["Fourth."]]


def test_a_turn_that_fails_raises_and_leaves_no_session(
    workspace: Path, settings: Settings
) -> None:
    models = Models([])  # the model can't be reached

    with pytest.raises(ZwansError, match="ran out of scripted responses"):
        asyncio.run(work("Go.", workspace, settings=settings, make_provider=models))

    store = SessionStore(settings[0].home / "sessions.db")
    assert store.recent() == []
    store.close()


def test_a_state_with_nothing_to_send_is_an_error(workspace: Path, settings: Settings) -> None:
    graph = one_node_graph(node(workspace, settings=settings, make_provider=Models()))

    with pytest.raises(ZwansError, match="no messages"):
        asyncio.run(graph.ainvoke({"messages": []}, thread("t1")))
