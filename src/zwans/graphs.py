"""Zwans as a step in a LangGraph workflow.

LangGraph is a runtime for long-running workflows: a graph of steps over shared state, saved
after each step so a run can pause for a person and resume after a restart. Zwans has its own
loop and doesn't run on it. This lets a workflow someone builds there hand a step to Zwans:
"plan, wait for approval, then have Zwans make the change" is a LangGraph graph whose last
node is a Zwans turn.

Two ways in, for LangGraph's two APIs:

- `node(workspace)` is a node for a `StateGraph`. It sends the state's last message to Zwans
  as the prompt and adds Zwans's reply to the messages.
- `agent(workspace)` is a workflow of its own, made with LangGraph's functional API: invoke
  it with a prompt and it returns the reply.

Each runs one ordinary Zwans turn in `workspace`, with Zwans's config, policy, sandbox and
tools, saved as a Zwans session like any other (`zwans --resume <id>` opens it). A LangGraph
thread keeps to one Zwans session: its id is kept in the graph's state (`zwans_session`) or
the workflow's checkpoint, and the next step on that thread carries on in it, so Zwans
remembers what it did.

What it doesn't do:

- Nobody is there to approve a tool call, so anything Zwans's policy would ask about is
  refused, as in any unattended run. Pass `mode="auto"` for work that changes things, and
  let the policy's rules and the sandbox be the limits; or put a LangGraph interrupt before
  the node, so the person approves the step rather than each call.
- A turn isn't split into LangGraph steps. If the process dies mid-turn, LangGraph runs the
  node again, which sends its prompt again: to the same Zwans session when the thread had
  one, which still holds what the cut-off turn did, or to a new one on the thread's first
  step. Files the turn had changed stay changed either way.

Zwans's events (events.py) go to LangGraph's custom stream as `{"zwans": {...}}`, so
`graph.stream(..., stream_mode="custom")` shows a turn's tool calls and text as they happen.

LangGraph is optional: `pip install 'zwans[langgraph]'`.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from zwans.config import Config, load_settings
from zwans.events import Error, Event
from zwans.messages import Message, TextBlock
from zwans.policy.rules import Mode
from zwans.runtime import ProviderFactory, open_session

try:
    from langchain_core.messages import AIMessage
    from langgraph.checkpoint.base import BaseCheckpointSaver
    from langgraph.config import get_stream_writer
    from langgraph.func import entrypoint
    from langgraph.graph import MessagesState
    from langgraph.pregel import Pregel
except ImportError as exc:  # said plainly, since the traceback names a module nobody asked for
    raise ImportError("zwans.graphs needs LangGraph: pip install 'zwans[langgraph]'") from exc

SESSION_KEY = "zwans_session"

type Settings = tuple[Config, Mapping[str, str]]


class ZwansState(MessagesState):
    """A graph state a Zwans node can use as it is: the messages, and the id of the Zwans
    session this thread works in. A state of your own needs the same two keys."""

    zwans_session: str


class ZwansError(RuntimeError):
    """A turn that failed: the model couldn't be reached, or the session couldn't start."""


@dataclass(frozen=True)
class Turn:
    reply: str  # the model's final message
    session: str  # the Zwans session's id, for the next turn to carry on in
    stop_reason: str  # "end_turn", or why it stopped short: "max_steps", "budget", ...
    dollars: float  # what the turn cost


class Node(Protocol):
    """What node() returns, typed so StateGraph.add_node takes it."""

    async def __call__(self, state: Any) -> dict[str, Any]: ...


@dataclass(frozen=True)
class _Setup:
    """How a node or workflow opens its sessions."""

    workspace: Path
    model: str | None
    mode: Mode | None
    settings: Settings | None  # None: read as the command line does, each turn
    make_provider: ProviderFactory | None


async def work(
    prompt: str,
    workspace: Path | str,
    *,
    session: str | None = None,
    model: str | None = None,
    mode: Mode | None = None,
    on_event: Callable[[Event], None] | None = None,
    settings: Settings | None = None,
    make_provider: ProviderFactory | None = None,
) -> Turn:
    """Run one Zwans turn in `workspace` and close the session again: in a new session, or
    in the saved one `session` names (which keeps its own folder). Raises ZwansError when the
    turn failed, and whatever opening a session raises (ConfigError, SessionError, ...).

    `settings` and `make_provider` replace the config read from disk and the model's
    provider, as tests do."""
    config, env = settings or load_settings()
    problems: list[str] = []

    def listen(event: Event) -> None:
        if isinstance(event, Error):
            problems.append(event.message)
        if on_event is not None:
            on_event(event)

    opened = open_session(
        config,
        env,
        workspace=Path(workspace),
        resume=session,
        model=model,
        mode=mode,
        listeners=[listen],
        make_provider=make_provider,
    )
    try:
        await opened.start()
        stop_reason = await opened.session.send(prompt)
        turn = Turn(
            reply=_reply(opened.session.messages),
            session=opened.id,
            stop_reason=stop_reason,
            dollars=opened.meter.turn_dollars,
        )
    finally:
        await opened.close()
    if stop_reason == "error":
        # The turn was taken back, so there's no reply, and a new session isn't kept.
        raise ZwansError("; ".join(problems) or "The turn failed.")
    return turn


def node(
    workspace: Path | str,
    *,
    model: str | None = None,
    mode: Mode | None = None,
    prompt: Callable[[Any], str] | None = None,
    key: str = SESSION_KEY,
    settings: Settings | None = None,
    make_provider: ProviderFactory | None = None,
) -> Node:
    """A StateGraph node that gives Zwans one turn in `workspace`.

    The prompt is the text of the state's last message, or what `prompt(state)` returns, for
    a prompt built from more of the state. The reply joins the state's messages as an AI
    message named "zwans". The Zwans session's id is kept in the state under `key`, so the
    thread's next step at this node carries on in it; two nodes with the same key share one
    session, and a key of their own each gives them one apiece. The state's schema must
    declare the key (ZwansState declares the default)."""
    setup = _Setup(Path(workspace), model, mode, settings, make_provider)

    async def zwans(state: Any) -> dict[str, Any]:
        text = prompt(state) if prompt is not None else _last_text(state)
        turn = await _work(setup, text, state.get(key))
        said = AIMessage(
            content=turn.reply,
            name="zwans",
            response_metadata={"stop_reason": turn.stop_reason, "dollars": turn.dollars},
        )
        return {"messages": [said], key: turn.session}

    return zwans


def agent(
    workspace: Path | str,
    *,
    model: str | None = None,
    mode: Mode | None = None,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    settings: Settings | None = None,
    make_provider: ProviderFactory | None = None,
) -> Pregel[Any, Any, Any, Any]:
    """Zwans as a LangGraph workflow, made with the functional API: `ainvoke(prompt, config)`
    runs one turn in `workspace` and returns the reply. With a `checkpointer`, a thread
    (`config["configurable"]["thread_id"]`) keeps to one Zwans session, turn after turn;
    without one, every call starts a new session. It runs async only: use `ainvoke` and
    `astream`."""
    setup = _Setup(Path(workspace), model, mode, settings, make_provider)

    async def zwans(prompt: str, *, previous: str | None = None) -> entrypoint.final[str, str]:
        turn = await _work(setup, prompt, previous)
        return entrypoint.final(value=turn.reply, save=turn.session)

    return entrypoint(checkpointer=checkpointer)(zwans)


async def _work(setup: _Setup, prompt: str, session: str | None) -> Turn:
    """One turn for a node or workflow, with its events sent to LangGraph's custom stream."""
    writer = get_stream_writer()
    return await work(
        prompt,
        setup.workspace,
        session=session or None,
        model=setup.model,
        mode=setup.mode,
        on_event=lambda event: writer({"zwans": event.model_dump()}),
        settings=setup.settings,
        make_provider=setup.make_provider,
    )


def _last_text(state: Any) -> str:
    messages = state.get("messages") or []
    if not messages:
        raise ZwansError("The state has no messages to take a prompt from.")
    last = messages[-1]
    # A LangChain message, or the plain {"role": ..., "content": ...} a state may also hold.
    text = last.get("content", "") if isinstance(last, dict) else last.text
    if not str(text).strip():
        raise ZwansError("The state's last message has no text to send as the prompt.")
    return str(text)


def _reply(messages: list[Message]) -> str:
    """The text of the turn's final message, or "" when it ended on a tool call."""
    last = messages[-1] if messages and messages[-1].role == "assistant" else None
    if last is None:
        return ""
    return "".join(block.text for block in last.content if isinstance(block, TextBlock)).strip()
