"""The session's own agent: an agent type (ext/agents.py) chosen with /agent or --agent, so
the conversation itself works as that agent, as OpenCode's primary agents do.

While one is on:
- its instructions go with each message, in a note, as plan mode's do (planning.py), so the
  system prompt and the earlier turns stay as they were and stay cached;
- a call to a tool its type doesn't list is refused, with a reason the model reads. The tools
  stay offered, which keeps the prompt cache too;
- its `permissions` make the policy's mode stricter, never looser;
- its `model`, when it names one, is the session's until the agent is switched off.

Switching it off tells the model once, with the next message, that it's no longer that
agent. Which agent is on isn't saved with the session: a resumed one starts without.
"""

from zwans.ext.agents import AgentType

TAG = "<agent>"
END_TAG = "</agent>"


def note(agent: AgentType) -> str:
    """What goes with each message while `agent` is the session's agent."""
    tools = f" Use only these tools: {', '.join(agent.tools)}." if agent.tools else ""
    lines = [f"{TAG}", f"You are working as the {agent.name} agent: {agent.description}{tools}"]
    if agent.instructions:
        lines += ["", agent.instructions]
    return "\n".join([*lines, END_TAG])


def ended(name: str) -> str:
    """The note for the first message after the agent is switched off."""
    return (
        f"{TAG}\nYou are no longer working as the {name} agent: its instructions and limits "
        f"no longer apply.\n{END_TAG}"
    )


def is_note(text: str) -> bool:
    return text.startswith(TAG)


def choosable(agents: list[AgentType]) -> list[AgentType]:
    """The agent types that can be the session's agent."""
    return [agent for agent in agents if agent.primary]
