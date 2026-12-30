"""A run with nobody there that stops at a call needing the person's OK, and carries on once
they answer, however much later (schedules.py).

Nothing runs while it waits. The conversation is saved as it stands, ending in the model's
calls, and beside it a `Waiting`: the call to approve, the results of the calls before it,
and what the run was allowed. Answering takes the wait, so only one answer counts, whichever
of the terminal, the web UI or another terminal it comes from. The turn then goes on from
the calls that haven't run.

The person approves what they were shown. When the call would by then change something else,
because the file has moved on, it's asked again (loop.gate).
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from zwans.messages import Message, ToolResultBlock, ToolUseBlock
from zwans.policy.engine import Approval, PermissionRequest

EXIT_WAITING = 3  # the exit code of a run that stopped to wait
EXIT_REFUSED = 4  # and of one that finished, with calls refused for want of permission
MOVED_ON = "Not run: it was waiting for the user's approval, and they sent something else instead."


class AnsweredElsewhere(Exception):
    def __init__(self) -> None:
        super().__init__(
            "This was already answered somewhere else, so the session has moved on. Open it "
            "again to see how it went."
        )


@dataclass(frozen=True)
class Unattended:
    """A run with nobody there, which stops to wait rather than have a call refused."""

    name: str  # the schedule's
    mode: str
    budget: float | None = None


@dataclass
class Waiting:
    call_id: str
    tool: str
    args: dict[str, Any]
    reason: str
    rules: list[str] = field(default_factory=list)  # what "always" would add
    preview: str | None = None
    # The calls in the same reply: results of those before it, the ids already shown, and
    # those the person has allowed that haven't run, with the change each was shown to make.
    results: list[dict[str, Any]] = field(default_factory=list)
    shown: list[str] = field(default_factory=list)
    allowed: dict[str, str | None] = field(default_factory=dict)
    changed: bool = False  # whether the turn has changed files
    broken: dict[str, str] = field(default_factory=dict)  # files it left that don't parse
    # The run's own, which carry on with it wherever it's answered.
    since: str = ""
    name: str = ""
    mode: str = ""
    budget: float | None = None
    session_rules: list[str] = field(default_factory=list)  # from earlier "always" answers

    def request(self) -> PermissionRequest:
        return PermissionRequest(
            self.call_id, self.tool, self.args, self.reason, tuple(self.rules), self.preview
        )

    def asked(self) -> str:
        """When it stopped, as "Thu 24 Dec 09:00"."""
        return f"{datetime.fromisoformat(self.since).astimezone():%a %d %b %H:%M}"

    def done(self) -> dict[str, ToolResultBlock]:
        blocks = [ToolResultBlock.model_validate(result) for result in self.results]
        return {block.tool_use_id: block for block in blocks}

    def belongs_to(self, messages: list[Message]) -> bool:
        """Whether the conversation still ends in the call this is about."""
        last = messages[-1] if messages else None
        return (
            last is not None
            and last.role == "assistant"
            and any(isinstance(b, ToolUseBlock) and b.id == self.call_id for b in last.content)
        )

    def of(self, run: Unattended, session_rules: list[str]) -> "Waiting":
        """This wait, as one of `run`'s."""
        self.since = datetime.now().astimezone().isoformat(timespec="seconds")
        self.name, self.mode, self.budget = run.name, run.mode, run.budget
        self.session_rules = session_rules
        return self

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "Waiting | None":
        """None for none, and for one saved by a version whose waits this one can't read."""
        try:
            return cls(**data) if data else None
        except TypeError:
            return None


@dataclass(frozen=True)
class Answered:
    """What the person said about a waiting call, and the change they were shown."""

    approval: Approval
    preview: str | None = None
    reason: str = ""


def answers(waiting: Waiting, approval: Approval) -> dict[str, Answered]:
    """The answers a turn carries on with: this one, and those given to calls that were still
    held back by it."""
    found = {call: Answered(Approval.ONCE, seen) for call, seen in waiting.allowed.items()}
    found[waiting.call_id] = Answered(approval, waiting.preview, waiting.reason)
    return found
