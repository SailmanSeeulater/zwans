"""How a command from a Markdown file runs when its header says `agent`, `model` or
`subagent` (custom_commands.py), the same in the terminal and the server.

With `agent` or `model`, the command's turn is an ordinary turn of the session, run as that
agent type or on that model; the session goes back to its own when the turn ends, as if
/agent and /model had been typed before it and undone after.

With `subagent: true`, the command's text goes to a subagent instead, through the Task tool's
own machinery: a fresh context, the session's permissions and hooks, the agent type's tools
and instructions when `agent` names one. Its work shows as a Task call that Zwans made, and
its report goes to the model with the next message, so the conversation's context only gets
the conclusion. The server runs it in the background, and the session takes prompts
meanwhile. The terminal runs it in the foreground, since the chat can't print a subagent's
work, or ask its permission questions, while you type; Ctrl+C stops it.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext

from zwans.config import ConfigError
from zwans.custom_commands import CustomCommand
from zwans.events import ToolCallRequested, ToolResult
from zwans.providers.catalog import canonical
from zwans.providers.router import helper
from zwans.runtime import OpenedSession, choose_agent
from zwans.tools.base import ToolError, ToolOutput
from zwans.tools.task import TaskInput, TaskTool


def check(opened: OpenedSession, command: CustomCommand) -> None:
    """Raise ConfigError if the command's agent or model can't be used here, before it runs."""
    if command.agent and not command.subagent:
        found = next((a for a in opened.agents if a.name == command.agent), None)
        if found is None:
            raise ConfigError(
                f"/{command.name} runs as {command.agent}, an agent type there isn't."
            )
        if not found.primary:
            raise ConfigError(
                f"/{command.name} runs as {command.agent}, which is only for subagents: give the "
                "command subagent: true."
            )
    if command.model:
        helper(opened.session.provider, canonical(command.model))  # raises when it can't be used


@contextmanager
def command_turn(opened: OpenedSession, command: CustomCommand) -> Iterator[None]:
    """Work as the command's agent and on its model inside, and as before after. Raises
    ConfigError for an agent or a model that can't be used, having changed nothing."""
    if command.subagent or not (command.agent or command.model):
        yield
        return
    session = opened.session
    provider = session.provider
    agent_before = session.agent
    model_before = str(getattr(provider, "model", "") or "")
    set_model = getattr(provider, "set_model", None)
    if command.model and not callable(set_model):
        raise ConfigError(
            f"/{command.name} runs on {command.model}, and this session can't switch."
        )

    def restore() -> None:
        if command.agent:
            session.set_agent(agent_before)  # which brings back a model the agent replaced
        now = str(getattr(provider, "model", "") or "")
        if model_before and now != model_before and callable(set_model):
            set_model(model_before)
        opened.model = str(getattr(provider, "model", "") or opened.model)

    if command.agent:
        choose_agent(opened, command.agent)
    try:
        if command.model and callable(set_model):
            set_model(canonical(command.model))
            opened.model = str(getattr(provider, "model", "") or command.model)
    except ConfigError:
        restore()
        raise
    try:
        yield
    finally:
        restore()


async def run_as_subagent(opened: OpenedSession, command: CustomCommand, task: str) -> ToolOutput:
    """Hand the command's text to a subagent and wait for its report, which also goes to the
    model with the next prompt. Raises ConfigError when subagents can't run here."""
    session = opened.session
    tool = next((t for t in session.tools if isinstance(t, TaskTool)), None)
    if tool is None:
        why = "a chat has none" if opened.chat else "subagents are off (subagents = false)"
        raise ConfigError(f"/{command.name} runs as a subagent, and {why}.")
    provider = helper(session.provider, canonical(command.model)) if command.model else None
    args = TaskInput(description=f"/{command.name}", prompt=task, agent=command.agent or None)
    call_id = f"command_{uuid.uuid4().hex[:12]}"
    shown = args.model_dump(exclude_none=True, exclude_defaults=True)
    session.emit(ToolCallRequested(call_id=call_id, name="Task", args=shown, by="zwans"))
    checkpoints = opened.checkpoints
    try:
        # It works outside the session's turns, so what it changes is noted as an agent's.
        async with checkpoints.working() if checkpoints is not None else nullcontext():
            output = await tool.run(args, session.ctx, provider)
    except ToolError as exc:
        output = ToolOutput(content=str(exc), is_error=True)
    except BaseException:  # stopped, as by Ctrl+C or closing the session
        session.emit(ToolResult(call_id=call_id, content="Stopped.", is_error=True))
        raise
    session.emit(ToolResult(call_id=call_id, content=output.content, is_error=output.is_error))
    how = "stopped before finishing" if output.is_error else "finished"
    session.reports.append(
        f"[The user's /{command.name} command had a subagent work on a task apart from this "
        f"conversation: {task[:300]}. It {how}. Its report:]\n\n{output.content}"
    )
    return output
