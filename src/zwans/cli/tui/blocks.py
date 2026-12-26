"""The conversation as blocks, built from the session's events: live ones as they come, and a
saved session's from its transcript.

A block holds what happened, not how it looks: draw.py turns one into lines. `version` goes up
whenever something in it changes, so lines drawn before are used again until then.
"""

import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from pydantic import ValidationError

from zwans.cli.input import MENTIONED
from zwans.cli.render import _block_end, summarize
from zwans.cli.tui.diff import counts, scan
from zwans.events import (
    AgentChanged,
    ContextCompacted,
    Error,
    Event,
    FollowChanged,
    GoalChanged,
    HookReported,
    JobFinished,
    LoopChecked,
    LoopEnded,
    ModelCalled,
    PermissionDenied,
    PermissionRequested,
    PermissionResolved,
    PermissionReviewed,
    PlanModeChanged,
    Rewound,
    Steered,
    StudyChanged,
    SubagentEvent,
    Suggested,
    TextDelta,
    ThinkingDelta,
    ToolCallRequested,
    ToolResult,
    TurnEnded,
    TurnResumed,
    TurnStarted,
    UsageUpdated,
    parse_event,
)
from zwans.study import study_line

EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit", "Rename"})
SMALL_DIFF = 14  # changed lines of an edit nobody was asked about, which shows itself
QUIET = (UsageUpdated, Suggested, Rewound, PlanModeChanged, AgentChanged)


@dataclass(eq=False)
class Block:
    depth: int = 0  # how far inside subagents it is
    open: bool = False
    full: bool = False  # opened all the way, when opening it shows only a part
    clipped: bool = False  # it's open and there's more, which opening it again shows
    version: int = 0
    drawn: Any = None  # draw.py's lines for it, and what they were drawn for

    def touch(self) -> None:
        self.version += 1

    @property
    def folds(self) -> bool:
        """Whether there's something to open."""
        return False

    @property
    def text(self) -> str:
        """What copying it gives."""
        return ""

    def searched(self) -> str:
        """The text a search looks in, folded parts too."""
        return self.text


@dataclass(eq=False)
class Prompt(Block):
    said: str = ""
    turn: int = 0
    extra: str = ""  # the files and images sent with it
    steered: bool = False  # sent while a turn ran
    queued: bool = False  # and not read by the model yet

    @property
    def folds(self) -> bool:
        return self.said.count("\n") > 9 or len(self.said) > 900

    @property
    def text(self) -> str:
        return self.said


@dataclass(eq=False)
class Reply(Block):
    """The model's words, in pieces of markdown that are finished, and the one being written."""

    pieces: list[str] = field(default_factory=list)
    tail: str = ""
    live: bool = True
    shown: int = 0  # of the tail's characters, so text that comes in bursts reads evenly
    drawn_pieces: list[Any] = field(default_factory=list)

    @property
    def text(self) -> str:
        return ("".join(self.pieces) + self.tail).strip("\n")

    def add(self, text: str) -> None:
        self.tail += text
        self.touch()

    def advance(self) -> bool:
        """Show a little more of what has come, faster the further behind it is. Whether
        anything changed."""
        behind = len(self.tail) - self.shown
        if behind <= 0:
            return False
        self.shown = min(len(self.tail), self.shown + max(3, behind // 5))
        cut = _block_end(self.tail[: self.shown])
        if cut is not None:
            self.pieces.append(self.tail[:cut])
            self.tail = self.tail[cut:]
            self.shown -= cut
        self.touch()
        return True

    def finish(self) -> None:
        if self.live:
            self.live = False
            self.shown = len(self.tail)
            while (cut := _block_end(self.tail)) is not None and cut < len(self.tail):
                self.pieces.append(self.tail[:cut])
                self.tail = self.tail[cut:]
            self.pieces.append(self.tail)
            self.tail = ""
            self.touch()


@dataclass(eq=False)
class Thought(Block):
    said: str = ""
    live: bool = True

    @property
    def folds(self) -> bool:
        return bool(self.said.strip())

    @property
    def text(self) -> str:
        return self.said.strip()


@dataclass(eq=False)
class Call(Block):
    id: str = ""
    name: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    by: str = "model"
    # "running", "asking", "waiting" (stopped until the person is back), "ok", "failed",
    # "denied" or "stopped"
    state: str = "running"
    started: float = 0.0
    took: float | None = None
    result: str = ""
    diff: str = ""
    preview: str = ""  # the change its question showed
    allowed: bool = False  # the person said yes to it
    reviewed: str = ""  # why auto mode's reviewer let it run without asking
    reason: str = ""
    notes: list[str] = field(default_factory=list)  # what hooks said of it
    inside: list[Block] = field(default_factory=list)  # what its subagent did
    images: int = 0

    @property
    def live(self) -> bool:
        return self.state in ("running", "asking")

    @property
    def folds(self) -> bool:
        return True

    @property
    def label(self) -> str:
        return summarize(self.name, self.args)

    @property
    def text(self) -> str:
        if self.name == "Bash" and isinstance(self.args.get("command"), str):
            return f"$ {self.args['command']}\n{self.result}".strip()
        return self.diff or self.result or self.label

    def searched(self) -> str:
        values = " ".join(str(v) for v in self.args.values())
        return f"{self.name} {values}\n{self.diff}\n{self.result}"


@dataclass(eq=False)
class Note(Block):
    """One quiet line from Zwans, with more to open when there is more."""

    said: str = ""
    kind: str = "quiet"  # "quiet", "ok", "warn" or "bad"
    more: str = ""  # markdown
    mark: str = "·"

    @property
    def folds(self) -> bool:
        return bool(self.more.strip())

    @property
    def text(self) -> str:
        return self.more.strip() or self.said

    def searched(self) -> str:
        return f"{self.said}\n{self.more}"


@dataclass(eq=False)
class Said(Block):
    """What a command printed, with its colours (said.py)."""

    command: str = ""  # what was typed, or "" for something Zwans said by itself
    printed: str = ""

    @property
    def text(self) -> str:
        return re.sub(r"\x1b\[[0-9;]*m", "", self.printed).strip("\n")


@dataclass(eq=False)
class End(Block):
    """The foot of a finished turn: how long it took and what it cost."""

    took: float = 0.0
    calls: int = 0
    dollars: float | None = None


@dataclass
class Changed:
    """What the session has done to one file."""

    added: int = 0
    removed: int = 0
    status: str = "changed"


class Conversation:
    """Every block so far, and what the side pane and the status line say about them."""

    def __init__(self) -> None:
        self.blocks: list[Block] = []
        self.calls: dict[str, Call] = {}
        self.shape = 0  # goes up when blocks are added or taken, or one opens
        self.running = False
        self.waiting = False  # the turn stopped for the person's OK
        self.turn = 0
        self.since = 0.0  # when the turn, or its running step, began
        self.step = ""  # what's running, as "Thinking" or "Bash pytest -q"
        self.step_since = 0.0
        self.todos: list[tuple[str, str]] = []  # a status and what's to do
        self.changed: dict[str, Changed] = {}
        self.context: dict[str, int] = {}  # what the last request held, by part
        self.suggestions: list[str] = []
        self._turn_calls = 0
        self._turn_dollars: float | None = 0.0
        self._reply: Reply | None = None
        self._thought: Thought | None = None
        self._runs: dict[str, dict[str, Call]] = {}  # each subagent's calls, by its task
        self.replaying = False

    # -- adding

    def add(self, block: Block) -> Block:
        self._close_text()
        at = len(self.blocks)
        while at and isinstance(before := self.blocks[at - 1], Prompt) and before.queued:
            at -= 1  # what's still to be read stays last
        self.blocks.insert(at, block)
        self.shape += 1
        return block

    def note(self, said: str, kind: str = "quiet", more: str = "", mark: str = "·") -> Note:
        note = Note(said=" ".join(said.split()), kind=kind, more=more, mark=mark)
        self.add(note)
        return note

    def remove(self, block: Block) -> None:
        if block in self.blocks:
            self.blocks.remove(block)
            self.shape += 1

    def toggle(self, block: Block) -> None:
        """Open a block, or all of it when only part shows, or close it again."""
        if block.folds:
            if block.open and block.clipped and not block.full:
                block.full = True
            else:
                block.open, block.full = not block.open, False
            block.clipped = False
            block.touch()
            self.shape += 1

    def visible(self) -> Iterator[Block]:
        """The blocks in order, with what subagents did after the call that's open."""
        yield from self._walk(self.blocks)

    def _walk(self, blocks: list[Block]) -> Iterator[Block]:
        for block in blocks:
            yield block
            if isinstance(block, Call) and block.open and block.inside:
                yield from self._walk(block.inside)

    @property
    def live_call(self) -> bool:
        return any(call.live for call in self.calls.values()) if self.running else False

    # -- events

    def replay(self, records: list[dict[str, Any]]) -> None:
        """Build a saved session's blocks from its transcript."""
        self.replaying = True
        for record in records:
            try:
                event: Any = parse_event(record)
            except ValidationError:
                event = SimpleNamespace(**{str(key): value for key, value in record.items()})
            self.on_event(event, _when(record.get("time")))
        self._close_text()
        for call in self.calls.values():
            if call.live:  # cut off, or still waiting for the person
                call.state = "stopped"
                call.touch()
        self.replaying = False
        self.running = False
        self.step = ""

    def on_event(self, event: Any, at: float | None = None) -> None:
        """Take in one event. One it can't make sense of is left out: a session must never
        stop because of how it's shown."""
        try:
            self._take(event, time.time() if at is None else at)
        except Exception as exc:
            self.note(f"Something here couldn't be shown ({type(exc).__name__}).")

    def _take(self, event: Any, at: float) -> None:
        match event:
            case TurnStarted(prompt=prompt, turn=turn, images=images, files=files):
                self.turn = turn or self.turn + 1
                self._begin(at)
                self._drop_queued(prompt)
                if prompt:
                    extra = _extra(prompt, images, files)
                    said = prompt.split(MENTIONED)[0]
                    self.add(Prompt(said=said, turn=self.turn, extra=extra))
            case TextDelta(text=text):
                self._say(text, at)
            case ThinkingDelta(text=text):
                self._think(text, at)
            case ToolCallRequested(call_id=call_id, name=name, args=args, by=by):
                self._call(Call(id=call_id, name=name, args=args, by=by, started=at), at)
            case TurnResumed(call_id=call_id, name=name, args=args):
                self._begin(at)
                call = self.calls.get(call_id)
                if call is None:
                    self._call(Call(id=call_id, name=name, args=args, started=at), at)
                else:
                    self._set(call, state="running", started=at)
                    self._now(at)
            case ToolResult(call_id=call_id):
                self._result(self.calls.get(call_id), event, at)
                self._now(at)
            case PermissionRequested(call_id=call_id, preview=preview, reason=reason):
                if call := self.calls.get(call_id):
                    self._set(call, state="asking", preview=preview or "", reason=reason)
                    self._now(at)
            case PermissionResolved(call_id=call_id, allowed=allowed):
                if call := self.calls.get(call_id):
                    state = "running" if allowed else "denied"
                    self._set(call, state=state, allowed=allowed, started=at)
                    self._now(at)
            case PermissionReviewed(call_id=call_id, decision=decision, reason=reason):
                # What it asks or refuses comes next, as an event that says why itself.
                if decision == "allow" and (call := self.calls.get(call_id)):
                    self._set(call, reviewed=" ".join(reason.split()) or "allowed")
            case PermissionDenied(call_id=call_id, reason=reason):
                if call := self.calls.get(call_id):
                    self._set(call, state="denied", reason=reason)
            case TurnEnded(stop_reason=reason, detail=detail):
                self._end(reason, detail, at)
            case SubagentEvent(task=task):
                self._subagent(task, event.inner(), at)
            case HookReported(event="follow_through"):
                self.note("Sent back: its reply left the work undone", "warn")
            case HookReported(call_id=call_id, message=message, event=hook):
                call = self.calls.get(call_id)
                if call is not None:
                    call.notes.append(f"{hook} hook: {message.strip()}")
                    call.touch()
                else:
                    self.note(f"{hook} hook: {_first(message)}", "warn", more=_fenced(message))
            case ContextCompacted(tokens_before=before, tokens_after=after, summary=summary):
                self.note(
                    f"Older messages summarized, {_k(before)} to {_k(after)} tokens",
                    more=summary,
                    mark="≈",
                )
                self._now(at)
            case ModelCalled():
                self._model_call(event)
            case Steered(text=text):
                self._drop_queued(text)
                self.add(Prompt(said=text.split(MENTIONED)[0], turn=self.turn, steered=True))
            case JobFinished(job=job, command=command, exit_code=code):
                kind = "quiet" if code == 0 else "warn"
                self.note(f"{job} finished with exit code {code}: {_first(command)}", kind)
            case LoopChecked(passed=False, check=check, round=round_, rounds=rounds, output=out):
                where = f"after round {round_} of {rounds}" if round_ else "to begin with"
                self.note(f"`{check}` fails {where}", "warn", more=_fenced(out), mark="↻")
            case LoopChecked():
                pass  # LoopEnded says so
            case LoopEnded(reason=reason, detail=detail):
                self.note(detail, "ok" if reason == "passed" else "warn", mark="↻")
            case GoalChanged(detail=detail):
                if detail:
                    self.note(f"Goal: {_first(detail)}", mark="◎")
            case FollowChanged(number=number, state=state, line=line, reason=reason):
                good = state == "ended" and reason in ("green", "merged")
                kind = "ok" if good else "warn" if state in ("asking", "ended") else "quiet"
                self.note(f"PR #{number}: {_first(line)}", kind, mark="◎")
            case StudyChanged(step=step, study=study):
                self.note(f"Study: {study_line(step, study)}", mark="◎")
            case Error(message=message):
                self._close_text()
                more = _fenced(message) if len(message.splitlines()) > 1 else ""
                self.note(_first(message), "bad", more=more, mark="!")
            case _ if isinstance(event, QUIET):
                if isinstance(event, Suggested):
                    self.suggestions = list(event.prompts)
            case _:
                self._other(event)

    def _other(self, event: Any) -> None:
        """An event this version doesn't know by its class: from a newer Zwans, or one added
        since this was written."""
        for name in ("detail", "message"):
            words = getattr(event, name, None)
            if isinstance(words, str) and words.strip():
                self.note(_first(words))
                return

    # -- the turn

    def _begin(self, at: float) -> None:
        self._close_text()
        self.running, self.waiting = True, False
        self.since = at
        self._turn_calls, self._turn_dollars = 0, 0.0
        self.suggestions = []
        self._step("Thinking", at)

    def _end(self, reason: str, detail: str, at: float) -> None:
        self._close_text()
        self.running = False
        self.waiting = reason == "waiting"
        self.step = ""
        for call in [*self.calls.values(), *(c for r in self._runs.values() for c in r.values())]:
            if call.live:
                self._set(call, state="waiting" if self.waiting else "stopped")
        self._runs.clear()
        if self.waiting:
            pass  # the call says so
        elif reason == "interrupted":
            self.note("Stopped. What was said so far is kept.", "warn", mark="■")
        elif reason not in ("end_turn", "error"):
            named = reason.replace("_", " ")
            self.note(f"Stopped: {named}{f', {detail}' if detail else ''}", "warn", mark="■")
        if reason != "error":
            took = max(0.0, at - self.since)
            self.add(End(took=took, calls=self._turn_calls, dollars=self._turn_dollars))

    def _step(self, step: str, at: float) -> None:
        if step != self.step:
            self.step, self.step_since = step, at

    def _now(self, at: float) -> None:
        """What the turn is doing: the first call still running, or the model."""
        if not self.running:
            return
        for call in reversed(self.calls.values()):
            if call.state == "running":
                self._step(f"{call.name} {call.label}".rstrip(), call.started)
                return
            if call.state == "asking":
                self._step("Waiting for you", at)
                return
        self._step("Thinking", at)

    def _model_call(self, event: ModelCalled) -> None:
        self._turn_calls += 1
        if event.dollars is None:
            self._turn_dollars = None
        elif self._turn_dollars is not None:
            self._turn_dollars += event.dollars
        if event.purpose == "turn":
            self.context = event.context.model_dump()

    # -- text

    def _say(self, text: str, at: float) -> None:
        if self._thought is not None:
            self._close_text()
        if self._reply is None:
            if not text.strip():
                return
            reply = Reply(live=not self.replaying)
            self.add(reply)
            self._reply = reply
            text = text.lstrip("\n")
        self._reply.add(text)
        self._step("Writing", at)

    def _think(self, text: str, at: float) -> None:
        if self._reply is not None:
            self._close_text()
        if self._thought is None:
            if not text.strip():
                return
            thought = Thought()
            self.add(thought)
            self._thought = thought
        self._thought.said += text
        self._thought.touch()
        self._step("Thinking", at)

    def _close_text(self) -> None:
        if self._reply is not None:
            self._reply.live = True  # so it's cut into its finished pieces
            self._reply.finish()
        if self._thought is not None:
            self._thought.live = False
            self._thought.touch()
        self._reply = self._thought = None

    def advance(self) -> bool:
        """Let a reply being written catch up with what has come."""
        return self._reply is not None and self._reply.advance()

    # -- calls

    def _call(self, call: Call, at: float) -> None:
        self.calls[call.id] = call
        self.add(call)
        if call.name == "TodoWrite":
            self.todos = _todos(call.args)
        self._now(at)

    def _set(self, call: Call, **values: Any) -> None:
        for name, value in values.items():
            setattr(call, name, value)
        call.touch()

    def _result(self, call: Call | None, event: ToolResult, at: float) -> None:
        if call is None:
            return
        denied = call.state == "denied"
        state = "denied" if denied else "failed" if event.is_error else "ok"
        self._set(
            call,
            state=state,
            result=event.content,
            diff=event.diff or "",
            images=event.images,
            took=None if denied else max(0.0, at - call.started),
        )
        for block in call.inside:
            if isinstance(block, Thought) and block.live:
                block.live = False
                block.touch()
        if event.diff:
            self.count(event.diff)
            # A change nobody was asked about shows itself, when it's small enough to.
            size = sum(counts(event.diff))
            if not self.replaying and not call.allowed and size <= SMALL_DIFF:
                call.open = True
                self.shape += 1

    def count(self, diff: str) -> None:
        for change in scan(diff):
            file = self.changed.setdefault(change.path, Changed())
            added, removed = change.counts
            file.added += added
            file.removed += removed
            if change.new or change.gone:
                file.status = "added" if change.new else "deleted"

    def _subagent(self, task: str, event: Event, at: float) -> None:
        """Something a subagent did, kept inside the call that started it."""
        parent = next(
            (
                call
                for call in reversed(self.calls.values())
                if call.name == "Task" and call.args.get("description") == task
            ),
            None,
        )
        if parent is None:
            parent = Call(id=f"task:{task}", name="Task", args={"description": task}, started=at)
            self.calls[parent.id] = parent
            self.add(parent)
        run = self._runs.setdefault(task, {})
        inside = parent.inside
        depth = parent.depth + 1
        match event:
            case SubagentEvent(task=inner):
                self._subagent(f"{task} > {inner}", event.inner(), at)
                return
            case ToolCallRequested(call_id=call_id, name=name, args=args):
                call = Call(id=call_id, name=name, args=args, started=at, depth=depth)
                run[call_id] = call
                self.calls[call_id] = call  # so a question about it finds it
                inside.append(call)
            case ToolResult(call_id=call_id):
                self._result(run.get(call_id), event, at)
            case PermissionRequested(call_id=call_id, preview=preview, reason=reason):
                if found := run.get(call_id):
                    self._set(found, state="asking", preview=preview or "", reason=reason)
            case PermissionResolved(call_id=call_id, allowed=allowed):
                if found := run.get(call_id):
                    self._set(
                        found,
                        state="running" if allowed else "denied",
                        allowed=allowed,
                        started=at,
                    )
            case TextDelta(text=text):
                last = inside[-1] if inside else None
                if not isinstance(last, Thought) or not last.live:
                    last = Thought(depth=depth)
                    inside.append(last)
                last.said += text
                last.touch()
            case Error(message=message):
                inside.append(Note(said=_first(message), kind="bad", mark="!", depth=depth))
            case HookReported(message=message, event=hook) if hook != "pre_tool":
                inside.append(Note(said=f"{hook} hook: {_first(message)}", depth=depth))
            case _:
                return
        if not isinstance(event, TextDelta) and inside:
            for block in inside:
                if isinstance(block, Thought) and block.live:
                    block.live = False
                    block.touch()
        parent.touch()
        if parent.open:
            self.shape += 1

    # -- steering

    def queue(self, text: str) -> None:
        """Something sent while a turn runs, shown until the model reads it."""
        said = text.split(MENTIONED)[0]
        self.blocks.append(Prompt(said=said, turn=self.turn, steered=True, queued=True))
        self.shape += 1

    def _drop_queued(self, text: str) -> None:
        said = text.split(MENTIONED)[0]
        for block in self.blocks:
            if isinstance(block, Prompt) and block.queued and block.said in said:
                self.blocks.remove(block)
                self.shape += 1
                return

    def unqueue(self) -> None:
        self.blocks = [b for b in self.blocks if not (isinstance(b, Prompt) and b.queued)]
        self.shape += 1


def _when(value: object) -> float:
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except ValueError:
        return 0.0


def _extra(prompt: str, images: int, files: list[dict[str, Any]]) -> str:
    names = [str(file.get("name", "a file")) for file in files]
    if MENTIONED in prompt:
        sent = prompt.split(MENTIONED, 1)[1]
        names += re.findall(r'^<(?:file|folder) path="([^"\n]+)">$', sent, re.MULTILINE)
    if images:
        names.append("an image" if images == 1 else f"{images} images")
    return ", ".join(dict.fromkeys(names))


def _todos(args: dict[str, Any]) -> list[tuple[str, str]]:
    todos = args.get("todos")
    return [
        (str(todo.get("status", "pending")), str(todo.get("content", "")))
        for todo in (todos if isinstance(todos, list) else [])
        if isinstance(todo, dict)
    ]


def _first(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def _fenced(text: str) -> str:
    fence = "`" * max(3, max((len(run) for run in re.findall(r"`+", text)), default=0) + 1)
    return f"{fence}\n{text.strip()}\n{fence}"


def _k(tokens: int) -> str:
    return f"{tokens / 1000:.1f}k" if tokens < 10_000 else f"{tokens / 1000:.0f}k"
