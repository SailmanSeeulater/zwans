"""The Goal tool: how the model says the session's goal (goal.py) is complete, or blocked.

The person sets the goal with /goal, and Zwans keeps sending the model back to it until it
calls this. That's all the model can do with a goal: it can't set, change or resume one, so
with no active goal the call is refused. `blocked` is refused in the goal's first round, so
it can't be the way out of work that only looked hard; one round of trying comes first.
"""

from typing import Literal, Protocol

from pydantic import BaseModel, Field

from zwans.events import Event
from zwans.goal import Goal
from zwans.tools.base import ToolContext, ToolError, ToolOutput

NO_GOAL = (
    "There's no active goal: only the user sets one, with /goal, and only they resume a "
    "paused one. Carry on with what they asked."
)
FIRST_ROUND = (
    "Not yet: this is the goal's first round. Try another approach before calling it blocked; "
    "if you're still stuck after that, call Goal with blocked again."
)


class GoalInput(BaseModel):
    status: Literal["complete", "blocked"] = Field(
        description="complete when the objective is met and checked; blocked when it can't "
        "go on without the user."
    )
    reason: str = Field(
        default="",
        description="For complete, one line saying what was done. For blocked, what stands "
        "in the way and what the user would need to do.",
    )


class Holder(Protocol):
    """The session the tool marks the goal of."""

    goal: Goal | None

    def emit(self, event: Event) -> None: ...


class GoalTool:
    name = "Goal"
    description = (
        "Mark the session's goal complete or blocked. The user sets a goal with /goal, and "
        "Zwans keeps sending you back to it until you call this. Call it with complete once "
        "the objective is met and you've checked it, with a one-line reason saying what was "
        "done; with blocked only when you truly can't go on without the user (access, a "
        "decision, something missing), saying what's needed. There's nothing to call it "
        "for when no goal is set."
    )
    input_model = GoalInput
    read_only = True  # it changes nothing in the workspace

    def __init__(self) -> None:
        self.parent: Holder | None = None  # set by the Session it's given to

    async def run(self, args: GoalInput, ctx: ToolContext) -> ToolOutput:
        holder = self.parent
        goal = holder.goal if holder is not None else None
        if holder is None or goal is None or goal.status != "active":
            raise ToolError(NO_GOAL)
        reason = " ".join(args.reason.split())
        if args.status == "blocked":
            if not reason:
                raise ToolError("Say in reason what blocks the goal and what would unblock it.")
            if goal.rounds_used < 2:
                raise ToolError(FIRST_ROUND)
        elif not reason:
            raise ToolError("Say in reason, in one line, what was done.")
        goal.status = args.status
        goal.reason = reason
        holder.emit(goal.changed(f"{args.status.capitalize()}: {reason}"))
        if args.status == "complete":
            return ToolOutput("Goal marked complete. Finish your reply to the user.")
        return ToolOutput("Goal marked blocked. Tell the user what you need from them.")
