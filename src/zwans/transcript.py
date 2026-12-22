"""Writes every event of a session to a JSONL file, one JSON object per line."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from zwans.events import Event

COPIED = "copied"  # on a usage record written again, which the usage ledger skips


class TranscriptWriter:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._file = path.open("a", encoding="utf-8")

    def on_event(self, event: Event) -> None:
        time = datetime.now(UTC).isoformat(timespec="milliseconds")
        record = {"time": time, **event.model_dump(mode="json")}
        self._file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._file.flush()  # keep the file complete even if the process is killed

    def append(self, records: list[dict[str, Any]]) -> None:
        """Write records as they were read from a transcript, as redo and a fork do. A model
        call's usage is marked as copied: it was paid for once, where it first happened."""
        for record in records:
            if record.get("type") == "usage_updated":
                record = {**record, COPIED: True}
            self._file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._file.flush()

    def close(self) -> None:
        self._file.close()


def read(path: Path) -> list[dict[str, Any]]:
    """A session's events from its transcript, without the turns a rewind dropped."""
    events: list[dict[str, Any]] = []
    if not path.exists():
        return events
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue  # a line cut short when Zwans was killed
        if not isinstance(record, dict):
            continue
        if record.get("type") == "rewound":
            cut = _first_turn_after(events, int(record.get("turn") or 0))
            del events[cut:]
        else:
            events.append(record)
    return events


STREAMED = ("text_delta", "thinking_delta")


def joined(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`events` with each run of streamed pieces of text as one, timed at its first. A model
    sends a token at a time, so a long session is nearly all pieces: 23,268 of 23,407 events
    in one. The events given aren't changed, only left out or copied."""
    out: list[dict[str, Any]] = []
    parts: list[str] = []  # the text of the run being gathered, whose copy is the last in out
    run: tuple[object, object] | None = None

    def close() -> None:
        if len(parts) > 1:
            piece = out[-1].get("event") or out[-1]
            piece["text"] = "".join(parts)

    for event in events:
        inner = event["event"] if event.get("type") == "subagent" else event
        kind = inner.get("type") if isinstance(inner, dict) else None
        if kind not in STREAMED or not isinstance(inner.get("text"), str):
            close()
            parts, run = [], None
            out.append(event)
        elif run == (kind, event.get("task")):
            parts.append(inner["text"])
        else:
            close()
            parts, run = [inner["text"]], (kind, event.get("task"))
            out.append(dict(event) if inner is event else {**event, "event": dict(inner)})
    close()
    return out


def after_turn(events: list[dict[str, Any]], turn: int) -> list[dict[str, Any]]:
    """The events of the turns after `turn`."""
    return events[_first_turn_after(events, turn) :]


def up_to_turn(events: list[dict[str, Any]], turn: int) -> list[dict[str, Any]]:
    """The events of `turn` and the turns before it."""
    return events[: _first_turn_after(events, turn)]


def _first_turn_after(events: list[dict[str, Any]], turn: int) -> int:
    """Where the first turn after `turn` starts in `events`, or the end when there's none.
    Transcripts from before turns were numbered count them instead."""
    count = 0
    for index, event in enumerate(events):
        if event.get("type") == "turn_started":
            count += 1
            if (event.get("turn") or count) > turn:
                return index
    return len(events)
