"""/goal: an objective the session keeps working towards until the agent says it's done.

`/loop until` fits a task whose end is a command that passes. Many tasks have no such
command: "migrate the settings page to the new form library" is done when the agent, having
looked, says it is. A goal is for those. A session has at most one, and Zwans keeps sending
the agent back to it, round after round, until the agent marks it complete or blocked with
the Goal tool (tools/goal.py), or the rounds run out.

The rules:

- Only the person sets, pauses, resumes, clears or resizes a goal. The model can only mark
  the active one complete or blocked, and subagents don't get the tool, since the goal is
  the session's, not a subtask's.
- A round is an ordinary turn, so it can be steered, undone and is counted in what the
  session cost. The first sends the objective, the next ones a short reminder that it isn't
  marked complete yet. The rounds stop once the model has marked the goal, after
  `max_rounds` of them, or when a turn stops early (interrupted, out of budget, an error or
  a refusal), as /loop's do. When they run out the goal stays active, and /goal resume
  gives it another `max_rounds`.
- `blocked` is accepted only from the goal's second round on: a model that would rather not
  do the work can call a task blocked at the first obstacle. DeepSeek Harness asks for three
  rounds in a row; one whole round of trying first is enough for Zwans, whose turns are long
  and may each run many tools.
- While a goal is active, every prompt carries a note with the objective: the rounds' and
  also what the person types in between, which stay single turns, so a Goal call in one of
  them counts too. As plan mode's note does (planning.py), it goes in the user's message,
  not the system prompt, which stays the same so earlier turns stay cached.
- A goal is saved with the session. Opened again, or forked, an active goal comes back
  paused, so nothing starts working on its own; /goal resume carries on.

/goal pause, /goal resume, /goal clear and /goal rounds <n> are commands only as exactly
those words. Anything longer is an objective: "/goal clear out the old fixtures" sets that.
"""

import asyncio
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Any, Literal, cast

from zwans.events import GoalChanged

if TYPE_CHECKING:
    from zwans.session import Session

type Status = Literal["active", "paused", "complete", "blocked"]

STATUSES = ("active", "paused", "complete", "blocked")
DEFAULT_ROUNDS = 10
MOST_ROUNDS = 50
TAG = "<goal>"
END_TAG = "</goal>"
# A turn that ended like this ends the rounds too, as in /loop (looping.py).
STOPPED = {"interrupted": "stopped", "budget": "budget", "error": "error", "refusal": "error"}
USAGE = (
    "/goal <objective> sets a goal and starts on it; /goal shows it; /goal pause, /goal "
    "resume and /goal clear; /goal rounds <n> sets how many rounds a run may take."
)


class GoalError(Exception):
    """A /goal that can't be done now; the message says why and what would do."""


@dataclass
class Goal:
    objective: str
    status: Status = "active"
    reason: str = ""  # why it's blocked, or what was done
    rounds_used: int = 0  # rounds run for it, over all its runs
    max_rounds: int = DEFAULT_ROUNDS  # rounds one run may take

    @property
    def finished(self) -> bool:
        return self.status in ("complete", "blocked")

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object) -> "Goal | None":
        """A goal as saved, or None for none, or for one this Zwans can't read."""
        if not isinstance(data, dict):
            return None
        objective = str(data.get("objective") or "").strip()
        status = data.get("status")
        if not objective or status not in STATUSES:
            return None
        try:
            used = max(0, int(data.get("rounds_used") or 0))
            most = int(data.get("max_rounds") or DEFAULT_ROUNDS)
        except (TypeError, ValueError):
            return None
        return cls(
            objective=objective,
            status=cast(Status, status),
            reason=str(data.get("reason") or ""),
            rounds_used=used,
            max_rounds=min(max(most, 1), MOST_ROUNDS),
        )

    def reopened(self) -> "Goal":
        """The goal in a session opened again or forked: paused, if it was active."""
        return replace(self, status="paused") if self.status == "active" else replace(self)

    def changed(self, detail: str) -> GoalChanged:
        return GoalChanged(
            objective=self.objective,
            status=self.status,
            reason=self.reason,
            rounds_used=self.rounds_used,
            max_rounds=self.max_rounds,
            detail=detail,
        )

    def note(self) -> str:
        """What goes with each prompt while the goal is active."""
        return (
            f"{TAG}\nThe user has set this session a goal: {self.objective}\n"
            "Work towards it. Once it's done and checked, call the Goal tool with status "
            "complete and a line saying what was done. If you truly can't go on without the "
            "user, call it with status blocked and say what's needed. Zwans keeps sending you "
            f"back to the goal until you do.\n{END_TAG}"
        )


def is_note(text: str) -> bool:
    """Whether a text block of a user's message is the goal's note, not what they wrote."""
    return text.startswith(TAG)


def again_prompt(goal: Goal, round_: int) -> str:
    """The prompt for a round after the first: `round_` of this run's `max_rounds`."""
    return (
        f"The goal isn't marked complete yet (round {round_} of {goal.max_rounds}). Carry "
        "on, or call Goal with complete or blocked."
    )


def describe(goal: Goal | None) -> str:
    """What /goal alone says."""
    if goal is None:
        return f"No goal. {USAGE}"
    rounds = f"{goal.rounds_used} round{'' if goal.rounds_used == 1 else 's'} so far"
    text = f"Goal ({goal.status}): {goal.objective}\n{rounds}, up to {goal.max_rounds} a run."
    if goal.reason:
        text += f" {'Blocked' if goal.status == 'blocked' else 'Done'}: {goal.reason}"
    nexts = {
        "active": "/goal pause stops it; /goal clear drops it.",
        "paused": "/goal resume carries on; /goal clear drops it.",
    }
    after = nexts.get(goal.status, "/goal <objective> sets a new one.")
    return f"{text}\n{after}"


@dataclass(frozen=True)
class Done:
    """What a /goal did: what to show the person, beyond the GoalChanged events that say
    what changed, and whether to start the rounds now."""

    said: str = ""
    run: bool = False


def command(session: "Session", argument: str) -> Done:
    """Do what /goal `argument` asks. Raises GoalError when it can't be done."""
    text = argument.strip()
    goal = session.goal
    word = text.lower()
    words = word.split()
    if not text:
        return Done(describe(goal))
    if word == "pause":
        if goal is None or goal.status != "active":
            raise GoalError("There's no active goal to pause.")
        goal.status = "paused"
        session.emit(goal.changed("Paused. /goal resume carries on."))
        return Done()
    if word == "resume":
        if goal is None:
            raise GoalError("There's no goal to resume: /goal <objective> sets one.")
        if goal.finished:
            raise GoalError(f"The goal is already {goal.status}. /goal <objective> sets a new one.")
        _check_tool(session)
        goal.status = "active"
        session.emit(goal.changed(f"Resumed, for up to {goal.max_rounds} rounds."))
        return Done(run=True)
    if word == "clear":
        if goal is None:
            raise GoalError("There's no goal to clear.")
        session.goal = None
        cleared = GoalChanged(objective=goal.objective, status="cleared", detail="Cleared.")
        session.emit(cleared)
        return Done()
    if len(words) == 2 and words[0] == "rounds" and words[1].lstrip("-").isdigit():
        rounds = int(words[1])
        if not 1 <= rounds <= MOST_ROUNDS:
            raise GoalError(f"Rounds go from 1 to {MOST_ROUNDS}.")
        if goal is None:
            raise GoalError("There's no goal yet: /goal <objective> sets one.")
        goal.max_rounds = rounds
        session.emit(goal.changed(f"Runs take up to {rounds} rounds."))
        return Done()
    if goal is not None and not goal.finished:
        raise GoalError(
            f"There's already a goal ({goal.status}): {goal.objective}\n/goal clear drops it "
            "before you set another; /goal resume carries it on."
        )
    _check_tool(session)
    session.goal = Goal(objective=text)
    session.emit(session.goal.changed(f"Set, for up to {DEFAULT_ROUNDS} rounds: {text}"))
    return Done(run=True)


def _check_tool(session: "Session") -> None:
    """Raise GoalError unless the model has the Goal tool, without which the rounds could
    only run out: in a run nobody is watching, or with the tool in disabled_tools."""
    if not any(tool.name == "Goal" for tool in session.tools):
        raise GoalError(
            "This session has no Goal tool to mark a goal done with, so it can't work on one."
        )


async def run_goal(session: "Session") -> str:
    """Work on the session's active goal, a round at a time, for up to `max_rounds` rounds.
    Returns why it stopped: "complete", "blocked", "rounds", "paused", "cleared",
    "stopped", "budget" or "error". Cancelling it (Ctrl+C, or Stop) ends it as "stopped",
    then re-raises."""
    goal = session.goal
    if goal is None:
        return "cleared"
    if goal.status != "active":
        return goal.status
    first = goal.rounds_used
    session.hear(f"/goal {goal.objective}")
    try:
        while goal.rounds_used < first + goal.max_rounds:
            goal.rounds_used += 1
            round_ = goal.rounds_used - first
            session.emit(goal.changed(f"Round {round_} of {goal.max_rounds}."))
            prompt = goal.objective if goal.rounds_used == 1 else again_prompt(goal, round_)
            stop_reason = await session.send(prompt)
            if session.goal is not goal:
                return "cleared"
            if goal.status != "active":  # marked complete or blocked, or paused meanwhile
                return goal.status
            if stop_reason in STOPPED:
                session.emit(
                    goal.changed(
                        f"The turn ended early ({stop_reason}), and the goal is still active. "
                        "/goal resume carries on."
                    )
                )
                return STOPPED[stop_reason]
        session.emit(
            goal.changed(
                f"{goal.max_rounds} rounds ran out before the goal was marked complete. "
                f"/goal resume gives it {goal.max_rounds} more."
            )
        )
        return "rounds"
    except asyncio.CancelledError:
        if session.goal is goal and goal.status == "active":
            session.emit(
                goal.changed("Stopped, and the goal is still active. /goal resume carries on.")
            )
        raise
