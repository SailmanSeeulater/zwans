"""Undo and redo as a pair: an undo keeps what it took back, so /redo can bring it back.

Undoing a turn takes back what it, and every turn after it, did to the files (checkpoints.py)
and drops them from the conversation. Files the person changed are left alone. Before that, what
it takes is kept with the session in sessions.db: a snapshot of the files as they were, the
dropped messages, and their events from the transcript. /redo brings back the latest undo's: the
files it put back return to how they were, and its turns come back at the end of the
conversation. Undos stack, so several /undo can be redone one at a time, newest first.

A new turn forgets them all, as in any editor: what it builds on isn't what the undone turns
built on. A redo also stops when a file the undo put back has changed since, rather than
overwrite that; other files changed since are left as they are.
"""

from dataclasses import dataclass
from pathlib import Path

from zwans import transcript
from zwans.checkpoints import Change, CheckpointError, Checkpoints
from zwans.store import SessionStore, Undone
from zwans.transcript import TranscriptWriter


class RedoError(Exception):
    """Nothing to redo, or redoing it would overwrite a change; the message says which."""


@dataclass(frozen=True)
class Redone:
    undone: Undone  # what was brought back
    changes: list[Change]  # what bringing back the files changed


async def take_back(
    store: SessionStore,
    checkpoints: Checkpoints,
    transcript_path: Path,
    session_id: str,
    turn: int,
    overwrite: bool = False,
) -> list[Change]:
    """Take back what `turn` and those after it did to the files, and keep what that and
    dropping those turns take, for `bring_back`. Returns what the files' going back changed.
    The conversation itself is cut when the session is reopened rewound, as before.
    Raises YoursError when the person has changed the same files since, unless `overwrite`,
    and CheckpointError or OSError, having changed nothing that's kept."""
    restored = await checkpoints.restore_keeping(turn, overwrite)
    messages = [m for m in store.load_messages(session_id) if (m.turn or 0) >= turn]
    events = transcript.after_turn(transcript.read(transcript_path), turn - 1)
    store.push_undone(session_id, Undone(turn, restored.before, restored.after, messages, events))
    return restored.changes


async def bring_back(
    store: SessionStore,
    checkpoints: Checkpoints | None,
    writer: TranscriptWriter,
    session_id: str,
) -> Redone:
    """Redo the latest undo: its files go back to how they were, and its turns return to the
    end of the conversation, saved and in the transcript. Reopen the session to see them.
    Raises RedoError."""
    undone = store.last_undone(session_id)
    if undone is None:
        raise RedoError("Nothing to redo.")
    if checkpoints is None or not checkpoints.available:
        why = checkpoints.problem if checkpoints else "Checkpoints are off (checkpoints = false)."
        raise RedoError(f"{why} So the files can't be brought back.")
    try:
        changes = await checkpoints.reapply(undone.before, undone.after)
    except (CheckpointError, OSError) as exc:
        raise RedoError(f"Couldn't redo: {exc}") from exc
    store.redo(session_id)
    writer.append(undone.events)
    return Redone(undone, changes)
