"""Sessions made from other sessions: a fork at a turn, and a session exported to a portable
JSON file and imported again.

A fork is a new session with the conversation up to a turn, working in the same folder. It
gets the original's checkpoints too, so its turns can be undone. Forking at an earlier turn
also puts the workspace's files back as they were after that turn, unless asked not to: the
later turns' changes are kept as an undo in the fork, so /redo there brings them back. The
original session is left as it was, though its later turns' files are then gone from the
folder until that redo. A fork keeps the session's goal (goal.py), paused if it was active.

An export holds a session's conversation, its events and what it is (title, model, folder,
system prompt), with a format name and version, so an import can tell what it's reading.
Keys and tokens that look like secrets are masked, as in a replay, and thinking blocks, whose
signatures only the model that wrote them can check, are left out. What a session cost isn't
carried over: the calls were paid for where they happened. An import refuses a file of an
unknown format or a newer version, and anything that doesn't validate, before it saves a thing.
The session's goal, when it has one, goes with it, and comes back paused. It was added without
a new version: an older Zwans reads the export as before, without it.
"""

import contextlib
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from zwans import __version__, redo, transcript
from zwans.checkpoints import Change, CheckpointError, Checkpoints, YoursError, listed
from zwans.config import Config
from zwans.events import Rewound
from zwans.goal import Goal
from zwans.messages import Message, TextBlock
from zwans.replay import scrub
from zwans.runtime import CHATS, is_chat
from zwans.store import TITLE_CHARS, SessionError, SessionInfo, SessionStore, new_id
from zwans.transcript import TranscriptWriter

FORMAT = "zwans-session"
VERSION = 1  # bumped when an older Zwans couldn't read what this one writes
KEPT_BLOCKS = {"text", "image", "tool_use", "tool_result"}


class CopyError(Exception):
    """A fork or an import that can't be made; the message says why."""


class NoWorkspace(CopyError):
    """An import whose folder isn't on this machine: one has to be chosen."""

    def __init__(self, workspace: str) -> None:
        super().__init__(
            f"The session worked in {workspace}, which isn't on this machine. Choose a folder "
            "to import it into."
        )
        self.workspace = workspace


@dataclass(frozen=True)
class Forked:
    info: SessionInfo
    turn: int  # the conversation goes up to the end of this turn
    put_back: bool  # whether the files went back as they were after it
    changes: list[Change]  # what putting them back changed


async def fork(
    config: Config, source_id: str, turn: int | None = None, files: bool = True
) -> Forked:
    """A new session with `source_id`'s conversation up to the end of `turn` (its last, when
    None). With `files`, a fork at an earlier turn puts the workspace's files back as they
    were then. Raises CopyError."""
    home = config.home
    store = SessionStore(home / "sessions.db")
    try:
        try:
            source = store.get(source_id)
        except SessionError as exc:
            raise CopyError(str(exc)) from exc
        last = source.turns
        turn = last if turn is None else turn
        if last == 0:
            raise CopyError(f"Session {source.id} has no turns to fork yet.")
        if not 1 <= turn <= last:
            raise CopyError(
                f"Session {source.id} has turns 1 to {last}, so there's no turn {turn}."
            )
        messages = store.load_messages(source.id)
        first = min((m.turn for m in messages if m.turn), default=None)
        if first is not None and turn < first:
            raise CopyError(
                f"Turns before {first} were summarized when the session was compacted, so the "
                f"earliest turn to fork at is {first}."
            )
        chat = is_chat(source.workspace, home)
        if not chat and not Path(source.workspace).is_dir():
            raise CopyError(f"Session {source.id} worked in {source.workspace}, which is gone.")
        events = transcript.read(home / "transcripts" / f"{source.id}.jsonl")
        fork_id = new_id()
        workspace = (home / CHATS / fork_id).resolve() if chat else Path(source.workspace)
        info = SessionInfo(
            id=fork_id, workspace=str(workspace), model=source.model, system=source.system
        )
        path = home / "transcripts" / f"{fork_id}.jsonl"
        checkpoints = None
        if config.checkpoints and not chat:
            checkpoints = await Checkpoints(workspace, home, source.id).branch(fork_id)
        put_back = (
            files
            and turn < last
            and checkpoints is not None
            and checkpoints.available
            and turn + 1 in await checkpoints.turns()
        )
        store.create(info)
        _keep_goal(store, fork_id, source.goal)
        if source.tainted:
            store.set_tainted(fork_id)
        store.set_said(fork_id, [(t, text) for t, text in source.said if t <= turn])
        writer = TranscriptWriter(path)
        try:
            if chat:
                workspace.mkdir(parents=True, exist_ok=True)
            changes: list[Change] = []
            if put_back:
                assert checkpoints is not None
                # The whole conversation, then an undo back to the turn, which /redo undoes.
                _save(store, info, messages, last, fork_title(source.label, turn))
                writer.append(events)
                changes = await redo.take_back(store, checkpoints, path, fork_id, turn + 1)
                store.rewind(fork_id, turn)
                writer.on_event(Rewound(turn=turn))
            else:
                kept = [m for m in messages if (m.turn or 0) <= turn]
                _save(store, info, kept, turn, fork_title(source.label, turn))
                writer.append(transcript.up_to_turn(events, turn))
        except (CheckpointError, OSError) as exc:
            writer.close()
            _forget(store, home, info)
            if isinstance(exc, YoursError):
                raise CopyError(
                    f"Couldn't fork it with the files as they were: {listed(exc.paths)} changed "
                    "since, outside the agent's turns. Fork it and leave the files as they are: "
                    f"/fork {turn} --keep-files."
                ) from exc
            raise CopyError(f"Couldn't fork it: {exc}") from exc
        writer.close()
        return Forked(store.get(fork_id), turn, put_back, changes)
    finally:
        store.close()


def fork_title(label: str, turn: int) -> str:
    """ "Fork of <title> at turn 3", with the title shortened so it all fits."""
    end = f" at turn {turn}"
    room = TITLE_CHARS - len("Fork of ") - len(end)
    label = label or "a session"
    if len(label) > room:
        label = label[: room - 1].rstrip(" ,.;:") + "…"
    return f"Fork of {label}{end}"


def export(config: Config, session_id: str) -> dict[str, Any]:
    """The session as a portable record, with secrets masked. Raises SessionError."""
    home = config.home
    store = SessionStore(home / "sessions.db")
    try:
        info = store.get(session_id)
        messages = store.load_messages(info.id)
    finally:
        store.close()
    events = transcript.read(home / "transcripts" / f"{info.id}.jsonl")
    return {
        "format": FORMAT,
        "version": VERSION,
        "zwans": __version__,
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "session": _scrubbed(
            {
                "id": info.id,
                "title": info.title,
                "name": info.name,
                "model": info.model,
                "workspace": info.workspace,
                "chat": is_chat(info.workspace, home),
                "system": info.system,
                "created_at": info.created_at,
                "updated_at": info.updated_at,
                "turns": info.turns,
                "goal": info.goal,
            }
        ),
        "messages": [_scrubbed(_portable(m)) for m in messages],
        "events": _scrubbed(events),
    }


def filename(session_id: str) -> str:
    return f"zwans-session-{session_id}.json"


class ExportedSession(BaseModel):
    id: str = ""
    title: str = ""
    name: str = ""
    model: str = Field(min_length=1)
    workspace: str = Field(min_length=1)
    chat: bool = False
    system: str
    created_at: str = ""
    turns: int = Field(ge=0)
    goal: dict[str, Any] | None = None  # added within version 1: older exports have none


class Exported(BaseModel):
    format: Literal["zwans-session"]
    version: int
    session: ExportedSession
    messages: list[Message]
    events: list[dict[str, Any]]


def read_export(data: object) -> Exported:
    """Check an export before anything is saved from it. Raises CopyError saying what's
    wrong: not an export at all, a version this Zwans can't read, or a part that's invalid."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise CopyError(f'That isn\'t a Zwans session export: it has no "format": "{FORMAT}".')
    version = data.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise CopyError("That export has no format version, so Zwans can't tell how to read it.")
    if version > VERSION:
        raise CopyError(
            f"That export is format version {version}, from a newer Zwans. This one reads "
            f"version {VERSION}: update Zwans to import it."
        )
    if version < 1:
        raise CopyError(f"Format version {version} isn't one Zwans has written.")
    try:
        exported = Exported.model_validate(data)
    except ValidationError as exc:
        error = exc.errors()[0]
        where = ".".join(str(part) for part in error["loc"])
        raise CopyError(f"That export isn't valid: {where}: {error['msg']}.") from exc
    for number, event in enumerate(exported.events):
        if not isinstance(event.get("type"), str):
            raise CopyError(f"That export isn't valid: events.{number} has no type.")
    return exported


def import_session(config: Config, data: object, workspace: Path | None = None) -> SessionInfo:
    """A new session from an export, working in `workspace`, or in the folder it worked in
    when that's on this machine. A chat becomes a new chat. Raises CopyError, NoWorkspace
    among them."""
    exported = read_export(data)
    about = exported.session
    home = config.home
    session_id = new_id()
    if about.chat:
        root = (home / CHATS / session_id).resolve()
    elif workspace is not None:
        root = workspace.expanduser().resolve()
        if not root.is_dir():
            raise CopyError(f"{workspace} isn't a folder.")
    else:
        root = Path(about.workspace).expanduser()
        if not root.is_dir():
            raise NoWorkspace(about.workspace)
        root = root.resolve()
    system = about.system
    if about.workspace != str(root):  # the prompt says where it works
        system = system.replace(about.workspace, str(root))
    info = SessionInfo(id=session_id, workspace=str(root), model=about.model, system=system)
    turns = max([about.turns, *(m.turn or 0 for m in exported.messages)])
    store = SessionStore(home / "sessions.db")
    try:
        store.create(info)
        if about.chat:
            root.mkdir(parents=True, exist_ok=True)
        _save(store, info, exported.messages, turns, about.title)
        if about.name:
            store.mark(session_id, name=about.name)
        _keep_goal(store, session_id, about.goal)
        if any(_untrusted(event) for event in exported.events):
            store.set_tainted(session_id)
        writer = TranscriptWriter(home / "transcripts" / f"{session_id}.jsonl")
        writer.append(exported.events)
        writer.close()
        return store.get(session_id)
    finally:
        store.close()


def _save(
    store: SessionStore, info: SessionInfo, messages: list[Message], turns: int, title: str
) -> None:
    store.append_messages(info.id, 0, messages)
    store.update(info.id, title=title, turns=turns, usage={})  # it cost nothing yet


def _untrusted(event: dict[str, Any]) -> bool:
    """Whether an event brought untrusted content into the conversation, a subagent's too."""
    inner = event.get("event")
    if event.get("type") == "subagent" and isinstance(inner, dict):
        return _untrusted(inner)
    return bool(event.get("untrusted")) and not event.get("is_error")


def _keep_goal(store: SessionStore, session_id: str, goal: dict[str, Any] | None) -> None:
    """Give a session made from another that one's goal, paused if it was active, so the
    copy doesn't start working by itself."""
    kept = Goal.from_dict(goal)
    if kept is not None:
        store.set_goal(session_id, kept.reopened().as_dict())


def _forget(store: SessionStore, home: Path, info: SessionInfo) -> None:
    """Take back a fork that failed halfway."""
    store.delete(info.id)
    (home / "transcripts" / f"{info.id}.jsonl").unlink(missing_ok=True)
    if is_chat(info.workspace, home):
        with contextlib.suppress(OSError):
            shutil.rmtree(info.workspace)


def _portable(message: Message) -> dict[str, Any]:
    """A message without its thinking blocks and other blocks kept only for the API."""
    data = message.model_dump(mode="json")
    kept = [block for block in data["content"] if block.get("type") in KEPT_BLOCKS]
    data["content"] = kept or [TextBlock(text="(thinking only)").model_dump()]
    return data


def _scrubbed(value: Any) -> Any:
    """`value` with secrets masked in every string, except an image's base64 data."""
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, list):
        return [_scrubbed(item) for item in value]
    if isinstance(value, dict):
        image = "media_type" in value and "data" in value
        return {
            key: item if image and key == "data" else _scrubbed(item) for key, item in value.items()
        }
    return value
