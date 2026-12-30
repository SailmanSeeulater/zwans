"""Who changed what in a session's folder: the agent, or the person beside it.

Checkpoints snapshot the folder as each turn starts and as it ends (checkpoints.py). What
differs across a turn is the agent's; what differs between one turn's end and the next one's
start is the person's, or a command's they left running. Undo and Ship go by this, so neither
takes the person's work for the agent's.

It goes by turns, not by who pressed the keys: a file the person saves while a turn runs
counts as the agent's.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

type State = tuple[str, str] | None  # a file's mode and blob; None when there's no file
type By = Literal["agent", "you"]
type Kind = Literal["agent", "you", "undo", "redo"]
type Whose = Literal["agent", "you", "both"]


@dataclass(frozen=True)
class Edit:
    by: By
    before: State
    after: State
    step: int  # which snapshot it came after, counting from the session's first
    commit: str  # that snapshot, which has the file as in `before`


@dataclass(frozen=True)
class Undoing:
    """What going back would do to one file."""

    before: State  # what it goes back to
    now: State
    commit: str  # the snapshot that has `before`
    yours: bool  # the person has changed it since the agent did, and would lose that


class Ledger:
    """Each file's edits, oldest first. Every edit starts from what the last one left."""

    def __init__(self) -> None:
        self.files: dict[str, list[Edit]] = {}
        self._undone: dict[str, list[list[Edit]]] = {}  # what undos took, for a redo

    def add(
        self, kind: Kind, step: int, commit: str, changes: Mapping[str, tuple[State, State]]
    ) -> None:
        """Note what changed between snapshot `step` and the next one."""
        for path, (before, after) in changes.items():
            edits = self.files.setdefault(path, [])
            settled = (
                (kind == "undo" and self._take_back(path, edits, after))
                or (kind == "redo" and self._bring_back(path, edits, after))
                or (kind == "you" and _put_back(edits, after))
            )
            if not settled:
                by: By = "you" if kind == "you" else "agent"
                edits.append(Edit(by, before, after, step, commit))
            if not edits:
                del self.files[path]

    def _take_back(self, path: str, edits: list[Edit], state: State) -> bool:
        for at in range(len(edits) - 1, -1, -1):
            if edits[at].before == state:
                self._undone.setdefault(path, []).append(edits[at:])
                del edits[at:]
                return True
        return False

    def _bring_back(self, path: str, edits: list[Edit], state: State) -> bool:
        taken = self._undone.get(path)
        if not taken or taken[-1][-1].after != state:
            return False
        edits.extend(taken.pop())
        return True

    def whose(self, path: str) -> Whose:
        return whose(self.files.get(path, []))

    def undoing(self, since: int) -> dict[str, Undoing]:
        """What going back to snapshot `since` does: the agent's edits from then on are taken
        back, and files only the person has touched since are left alone."""
        found: dict[str, Undoing] = {}
        for path, edits in self.files.items():
            later = [edit for edit in edits if edit.step >= since]
            first = next((i for i, edit in enumerate(later) if edit.by == "agent"), None)
            if first is None:
                continue
            taken = later[first:]
            before, now = taken[0].before, taken[-1].after
            if before != now:
                yours = any(edit.by == "you" for edit in taken)
                found[path] = Undoing(before, now, taken[0].commit, yours)
        return found


def whose(edits: list[Edit]) -> Whose:
    by = {edit.by for edit in edits}
    return "both" if len(by) == 2 else "you" if by == {"you"} else "agent"


def _put_back(edits: list[Edit], state: State) -> bool:
    """Whether the person's latest edits, with this one, come to nothing; they're dropped."""
    for at in range(len(edits) - 1, -1, -1):
        if edits[at].by != "you":
            return False
        if edits[at].before == state:
            del edits[at:]
            return True
    return False
