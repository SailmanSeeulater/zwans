"""Saves sessions in SQLite, so they can be listed, resumed, and rewound."""

import json
import secrets
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from zwans.events import (
    ContextCompacted,
    Event,
    GoalChanged,
    StudyChanged,
    TurnEnded,
    TurnStarted,
    UsageUpdated,
)
from zwans.loop import answer_pending_calls, user_text
from zwans.messages import Message
from zwans.pricing import CostMeter
from zwans.session import Session
from zwans.waiting import Waiting

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    workspace TEXT NOT NULL,
    model TEXT NOT NULL,
    system TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    turns INTEGER NOT NULL DEFAULT 0,
    usage TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS messages (
    session_id TEXT NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    turn INTEGER NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (session_id, position)
);
CREATE TABLE IF NOT EXISTS undone (
    session_id TEXT NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (session_id, position)
);
"""
# A session's row with its turns made at least the latest turn among its saved messages, as a
# session killed mid-turn by an older version was saved without counting that turn.
SELECT = """
SELECT sessions.*, MAX(sessions.turns, COALESCE(
    (SELECT MAX(turn) FROM messages WHERE session_id = sessions.id), 0)) AS last_turn
FROM sessions
"""
# Columns added after the first release, added to older databases when they're opened.
LATER_COLUMNS = {
    "name": "TEXT NOT NULL DEFAULT ''",  # the person's own name for it, kept over the title
    "pinned": "INTEGER NOT NULL DEFAULT 0",
    "goal": "TEXT NOT NULL DEFAULT ''",  # the session's goal (goal.py) as JSON; '' for none
    "study": "TEXT NOT NULL DEFAULT ''",  # what it's learning (study.py), the same way
    # The call a run with nobody there stopped at (waiting.py), the same way.
    "waiting": "TEXT NOT NULL DEFAULT ''",
    "tainted": "INTEGER NOT NULL DEFAULT 0",  # whether it has read untrusted content
    # What the person typed (Session.said), as JSON; '' for nothing, or from before it was.
    "said": "TEXT NOT NULL DEFAULT ''",
}
TITLE_CHARS = 80


class SessionError(Exception):
    pass


@dataclass
class Undone:
    """What an undo took back, kept so /redo can bring it back (redo.py)."""

    turn: int  # the first turn it took back; the ones after it went too
    before: str  # the checkpoint the files went back to
    after: str  # a snapshot of the files as they were just before the undo
    messages: list[Message] = field(default_factory=list)  # of `turn` and later
    events: list[dict[str, Any]] = field(default_factory=list)  # from the transcript

    def prompt(self) -> str:
        """The prompt that started `turn`."""
        for message in self.messages:
            if message.role == "user" and message.turn == self.turn:
                return user_text(message)
        return ""

    def to_json(self) -> str:
        return json.dumps(
            {
                "turn": self.turn,
                "before": self.before,
                "after": self.after,
                "messages": [m.model_dump(mode="json") for m in self.messages],
                "events": self.events,
            }
        )

    @classmethod
    def from_json(cls, text: str) -> "Undone":
        data = json.loads(text)
        return cls(
            turn=int(data["turn"]),
            before=str(data["before"]),
            after=str(data["after"]),
            messages=[Message.model_validate(m) for m in data["messages"]],
            events=list(data["events"]),
        )


@dataclass
class SessionInfo:
    id: str
    workspace: str
    model: str
    system: str  # saved, because a resumed session must send exactly the same system prompt
    title: str = ""
    turns: int = 0
    usage: dict[str, Any] = field(default_factory=dict)  # a CostMeter snapshot
    created_at: str = ""
    updated_at: str = ""
    name: str = ""  # given by the person; the title is from the first prompt
    pinned: bool = False
    goal: dict[str, Any] | None = None  # the session's goal, as Goal.as_dict() gave it
    study: dict[str, Any] | None = None  # and its study, as Study.as_dict() did
    waiting: dict[str, Any] | None = None  # what it waits for, as Waiting.as_dict() did
    tainted: bool = False  # it has read untrusted content, so commands are held to more
    said: list[tuple[int, str]] = field(default_factory=list)  # typed by the person, by turn

    @property
    def label(self) -> str:
        return self.name or self.title


class SessionStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA)
        if self._missing_columns():
            # Looked at again once nobody else can write: two requests opening it at once,
            # as when a page loads after an update, would both try to add the same column.
            self._db.execute("BEGIN IMMEDIATE")
            with self._db:
                for column in self._missing_columns():
                    kind = LATER_COLUMNS[column]
                    self._db.execute(f"ALTER TABLE sessions ADD COLUMN {column} {kind}")

    def _missing_columns(self) -> list[str]:
        have = {row["name"] for row in self._db.execute("PRAGMA table_info(sessions)")}
        return [column for column in LATER_COLUMNS if column not in have]

    def close(self) -> None:
        self._db.close()

    def create(self, info: SessionInfo) -> None:
        now = _now()
        with self._db:
            self._db.execute(
                "INSERT INTO sessions (id, created_at, updated_at, workspace, model, system)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (info.id, now, now, info.workspace, info.model, info.system),
            )

    def get(self, id_or_prefix: str) -> SessionInfo:
        """Find a session by its id, or by the start of it when that's unambiguous."""
        rows = self._db.execute(
            f"{SELECT} WHERE substr(id, 1, length(?)) = ? ORDER BY updated_at DESC",
            (id_or_prefix, id_or_prefix),
        ).fetchall()
        if not rows:
            raise SessionError(f"No saved session starts with {id_or_prefix!r}.")
        exact = [row for row in rows if row["id"] == id_or_prefix]
        if len(rows) > 1 and not exact:
            raise SessionError(
                f"{len(rows)} sessions start with {id_or_prefix!r}. Give more of it."
            )
        return _info((exact or rows)[0])

    def recent(self, limit: int = 20) -> list[SessionInfo]:
        """The pinned sessions, then the latest, with something in them. Empty ones, which
        older versions left behind whenever Zwans was opened and closed again, are left out.
        One rewound to before its first turn has no messages, but its title says it had turns,
        and it's listed."""
        rows = self._db.execute(
            f"{SELECT} WHERE sessions.title != ''"
            " OR EXISTS (SELECT 1 FROM messages WHERE session_id = sessions.id)"
            " ORDER BY pinned DESC, updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_info(row) for row in rows]

    def delete(self, session_id: str) -> None:
        with self._db:  # its messages go with it (ON DELETE CASCADE)
            self._db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def load_messages(self, session_id: str) -> list[Message]:
        rows = self._db.execute(
            "SELECT body FROM messages WHERE session_id = ? ORDER BY position", (session_id,)
        ).fetchall()
        return [Message.model_validate_json(row["body"]) for row in rows]

    def append_messages(self, session_id: str, start: int, messages: Sequence[Message]) -> None:
        with self._db:
            self._insert(session_id, start, messages)

    def replace_messages(self, session_id: str, messages: Sequence[Message]) -> None:
        """Save a rewritten history, such as after a compaction."""
        with self._db:
            self._db.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            self._insert(session_id, 0, messages)

    def update(self, session_id: str, *, title: str, turns: int, usage: dict[str, Any]) -> None:
        with self._db:
            self._db.execute(
                "UPDATE sessions SET title = ?, turns = ?, usage = ?, updated_at = ? WHERE id = ?",
                (title, turns, json.dumps(usage), _now(), session_id),
            )

    def mark(self, session_id: str, *, name: str | None = None, pinned: bool | None = None) -> None:
        """Rename or pin a session, or both. An empty name gives back the title from its
        first prompt. Neither counts as using it, so it doesn't move up the recent list."""
        with self._db:
            if name is not None:
                self._db.execute(
                    "UPDATE sessions SET name = ? WHERE id = ?", (name_of(name), session_id)
                )
            if pinned is not None:
                self._db.execute(
                    "UPDATE sessions SET pinned = ? WHERE id = ?", (int(pinned), session_id)
                )

    def set_title(self, session_id: str, title: str) -> None:
        """A better title than the first prompt, written once its first turn is done."""
        with self._db:
            self._db.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session_id))

    def set_goal(self, session_id: str, goal: dict[str, Any] | None) -> None:
        """Save the session's goal (goal.py), or that it has none."""
        text = json.dumps(goal) if goal is not None else ""
        with self._db:
            self._db.execute("UPDATE sessions SET goal = ? WHERE id = ?", (text, session_id))

    def set_study(self, session_id: str, study: dict[str, Any] | None) -> None:
        """Save what the session is learning (study.py), or that it's nothing."""
        text = json.dumps(study) if study is not None else ""
        with self._db:
            self._db.execute("UPDATE sessions SET study = ? WHERE id = ?", (text, session_id))

    def set_waiting(self, session_id: str, waiting: dict[str, Any] | None) -> None:
        """Save the call the session waits for an answer to (waiting.py), or that it's none."""
        text = json.dumps(waiting) if waiting is not None else ""
        with self._db:
            self._db.execute("UPDATE sessions SET waiting = ? WHERE id = ?", (text, session_id))

    def claim_waiting(self, session_id: str, call_id: str, since: str) -> bool:
        """Take the session's wait, to answer it. False when it isn't there any more: only
        the first of two answers gets it, and an old page can't answer a newer question."""
        self._db.execute("BEGIN IMMEDIATE")  # nobody else can take it in between
        with self._db:
            row = self._db.execute(
                "SELECT waiting FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
            waiting = json.loads(row["waiting"]) if row and row["waiting"] else {}
            if (waiting.get("call_id"), waiting.get("since")) != (call_id, since):
                return False
            self._db.execute("UPDATE sessions SET waiting = '' WHERE id = ?", (session_id,))
        return True

    def waiting(self) -> list[SessionInfo]:
        """The sessions waiting for an answer, the longest-waiting first."""
        rows = self._db.execute(f"{SELECT} WHERE sessions.waiting != '' ORDER BY updated_at")
        return [_info(row) for row in rows.fetchall()]

    def set_tainted(self, session_id: str) -> None:
        """Record that the session has read untrusted content, which a resumed one still has."""
        with self._db:
            self._db.execute("UPDATE sessions SET tainted = 1 WHERE id = ?", (session_id,))

    def set_said(self, session_id: str, said: Sequence[tuple[int, str]]) -> None:
        """Save what the person has typed, which auto mode's reviewer goes by."""
        text = json.dumps(list(said)) if said else ""
        with self._db:
            self._db.execute("UPDATE sessions SET said = ? WHERE id = ?", (text, session_id))

    def set_model(self, session_id: str, model: str) -> None:
        """Record a /model switch, so resuming the session uses the new model."""
        with self._db:
            self._db.execute("UPDATE sessions SET model = ? WHERE id = ?", (model, session_id))

    def rewind(self, session_id: str, turn: int) -> None:
        """Delete every turn after `turn`. Turns already summarized away can't be returned to,
        but 0, an empty conversation, always can."""
        turns = self.get(session_id).turns
        if turn >= turns:
            raise SessionError(
                f"Session {session_id} has {turns} turn{'' if turns == 1 else 's'}, so there "
                f"are no turns after turn {turn} to drop."
            )
        (first,) = self._db.execute(
            "SELECT MIN(turn) FROM messages WHERE session_id = ?", (session_id,)
        ).fetchone()
        if first is not None and 0 < turn < first:
            raise SessionError(
                f"Turns before {first} were summarized when the session was compacted, "
                f"so the earliest turn to rewind to is {first}."
            )
        with self._db:
            self._db.execute(
                "DELETE FROM messages WHERE session_id = ? AND turn > ?", (session_id, turn)
            )
            self._db.execute(
                "UPDATE sessions SET turns = MIN(turns, ?), waiting = '', updated_at = ?"
                " WHERE id = ?",  # what it waited for was in the last turn, now gone
                (turn, _now(), session_id),
            )

    def push_undone(self, session_id: str, undone: Undone) -> None:
        """Keep what an undo took back, on top of what earlier undos took."""
        with self._db:
            self._db.execute(
                "INSERT INTO undone (session_id, position, body) VALUES (?, "
                "(SELECT COALESCE(MAX(position), 0) + 1 FROM undone WHERE session_id = ?), ?)",
                (session_id, session_id, undone.to_json()),
            )

    def last_undone(self, session_id: str) -> Undone | None:
        """What the latest undo took back, which /redo would bring back; None if nothing."""
        row = self._db.execute(
            "SELECT body FROM undone WHERE session_id = ? ORDER BY position DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        return Undone.from_json(row["body"]) if row else None

    def clear_undone(self, session_id: str) -> None:
        """Forget what undos took back: a new turn means there's nothing left to redo."""
        with self._db:
            self._db.execute("DELETE FROM undone WHERE session_id = ?", (session_id,))

    def redo(self, session_id: str) -> Undone:
        """Put the latest undo's messages back at the end of the conversation, and forget it.
        Raises SessionError when there's nothing to redo."""
        undone = self.last_undone(session_id)
        if undone is None:
            raise SessionError("Nothing to redo.")
        (end,) = self._db.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM messages WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        last = max((m.turn or 0 for m in undone.messages), default=undone.turn)
        with self._db:
            self._insert(session_id, end, undone.messages)
            self._db.execute(
                "UPDATE sessions SET turns = MAX(turns, ?), updated_at = ? WHERE id = ?",
                (last, _now(), session_id),
            )
            self._db.execute(
                "DELETE FROM undone WHERE session_id = ? AND position = "
                "(SELECT MAX(position) FROM undone WHERE session_id = ?)",
                (session_id, session_id),
            )
        return undone

    def _insert(self, session_id: str, start: int, messages: Sequence[Message]) -> None:
        self._db.executemany(
            "INSERT INTO messages (session_id, position, turn, body) VALUES (?, ?, ?, ?)",
            [
                (session_id, start + offset, message.turn or 0, message.model_dump_json())
                for offset, message in enumerate(messages)
            ],
        )


def load_session(
    store: SessionStore, id_or_prefix: str, rewind_to: int | None = None
) -> tuple[SessionInfo, list[Message], bool]:
    """Load a saved session to resume it. Returns its info, its messages, and whether tool
    calls left unanswered (Zwans was killed mid-tool) had to be answered. Those of a session
    that waits for the person's OK (`info.waiting`) are left for their answer."""
    info = store.get(id_or_prefix)
    if rewind_to is not None:
        store.rewind(info.id, rewind_to)
        info = store.get(info.id)
    messages = store.load_messages(info.id)
    waiting = Waiting.from_dict(info.waiting)
    if waiting is not None and waiting.belongs_to(messages):
        return info, messages, False
    if info.waiting is not None:  # it can't be carried on
        store.set_waiting(info.id, None)
        info.waiting = None
    return info, messages, answer_pending_calls(messages)


class SessionRecorder:
    """Listens to a session's events and saves its messages and totals as they change."""

    def __init__(
        self,
        store: SessionStore,
        session_id: str,
        session: Session,
        meter: CostMeter,
        saved: int = 0,
        title: str = "",
    ) -> None:
        self.store = store
        self.session_id = session_id
        self.session = session
        self.meter = meter
        self.title = title
        # Whether this recorder gave the title. One it was given came from a turn that ran,
        # even if a rewind has since dropped it, and it's what keeps such a session.
        self._titled = False
        self._saved = saved  # how many of session.messages are already in the database
        permissions = session.permissions
        self._tainted = permissions is not None and permissions.tainted  # as it's saved
        self._said = list(session.said)

    def on_event(self, event: Event) -> None:
        if isinstance(event, TurnStarted):
            self.store.clear_undone(self.session_id)  # a new turn: nothing left to redo
        if isinstance(event, TurnStarted) and not self.title:
            self.title = title_of(event.prompt)
            self._titled = True
        if isinstance(event, TurnEnded) and not self.session.messages and self._titled:
            self.title = ""  # the only turn failed and was taken back
            self._titled = False
        self.save(rewritten=isinstance(event, ContextCompacted))
        if isinstance(event, GoalChanged):
            goal = self.session.goal
            self.store.set_goal(self.session_id, goal.as_dict() if goal is not None else None)
        # Its steps, and at the end of a turn the pages opened since the last one.
        if isinstance(event, StudyChanged | TurnEnded) and self.session.study is not None:
            self.store.set_study(self.session_id, self.session.study.as_dict())
        if isinstance(event, TurnEnded) and self.session.waiting is not None:
            self.store.set_waiting(self.session_id, self.session.waiting.as_dict())
        permissions = self.session.permissions
        if permissions is not None and permissions.tainted and not self._tainted:
            self.store.set_tainted(self.session_id)
            self._tainted = True
        if self.session.said != self._said:
            self._said = list(self.session.said)
            self.store.set_said(self.session_id, self._said)
        # Saved as the turn starts and after each model call, not only as it ends, so a turn
        # that Zwans was killed in the middle of still counts, and so does what it cost.
        if isinstance(event, TurnStarted | UsageUpdated | TurnEnded):
            self.store.update(
                self.session_id,
                title=self.title,
                turns=self.session.turn,
                usage=self.meter.snapshot(),
            )

    def save(self, rewritten: bool = False) -> None:
        """Save messages added since the last save, or all of them after a rewrite."""
        messages = self.session.messages
        if rewritten or len(messages) < self._saved:
            self._stamp(messages)
            self.store.replace_messages(self.session_id, messages)
        elif len(messages) > self._saved:
            new = messages[self._saved :]
            self._stamp(new)
            self.store.append_messages(self.session_id, self._saved, new)
        self._saved = len(messages)

    def _stamp(self, messages: Sequence[Message]) -> None:
        """Messages the loop added belong to the turn that's running."""
        for message in messages:
            if message.turn is None:
                message.turn = self.session.turn


def new_id() -> str:
    """A new session's id: when it started, and a few random characters."""
    return f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"


def title_of(prompt: str) -> str:
    """A session's title: the first paragraph of its first prompt, on one line, shortened at
    a word. That leaves out the files @mentions add, which follow a blank line."""
    first = prompt.strip().split("\n\n", 1)[0]
    title = " ".join(first.split())
    if len(title) <= TITLE_CHARS:
        return title
    cut = title[: TITLE_CHARS - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:") + "…"


def name_of(text: str) -> str:
    """A name the person gave, on one line and no longer than a title."""
    return " ".join(text.split())[:TITLE_CHARS]


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _info(row: sqlite3.Row) -> SessionInfo:
    return SessionInfo(
        id=row["id"],
        workspace=row["workspace"],
        model=row["model"],
        system=row["system"],
        title=title_of(row["title"]),  # older versions saved the prompt as it was
        turns=row["last_turn"],
        usage=json.loads(row["usage"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        name=row["name"],
        pinned=bool(row["pinned"]),
        goal=json.loads(row["goal"]) if row["goal"] else None,
        study=json.loads(row["study"]) if row["study"] else None,
        waiting=json.loads(row["waiting"]) if row["waiting"] else None,
        tainted=bool(row["tainted"]),
        said=[(int(turn), str(text)) for turn, text in json.loads(row["said"] or "[]")],
    )
