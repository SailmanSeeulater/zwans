"""`zwans run --output json|events`: a run as data, for scripts and CI.

Standard output carries JSON and nothing else: one result object, after each event on a line of
its own with `events`. What Zwans would print goes to standard error. A result is written
however the run ends, even when it couldn't start, so whatever reads it always has one.
"""

import json
import os
import sys
import time
from collections.abc import Callable
from contextlib import redirect_stdout
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, TextIO

from zwans.events import (
    Error,
    Event,
    PermissionDenied,
    ToolCallRequested,
    TurnEnded,
    UsageUpdated,
    unwrap,
)
from zwans.messages import TextBlock
from zwans.runtime import OpenedSession
from zwans.waiting import EXIT_REFUSED

VERSION = 1  # of the result's shape: raised when a field changes meaning or goes


class Output(StrEnum):
    TEXT = "text"
    JSON = "json"
    EVENTS = "events"


class JsonRun:
    """Follows one run and writes it as JSON."""

    def __init__(self, out: TextIO, events: bool = False) -> None:
        self.out = out
        self.events = events
        self.started = time.monotonic()
        self.error: str | None = None  # why it failed, the last reason given
        self._found: dict[str, Any] = {}  # what `collect` read from the session
        self._stop: str | None = None
        self._detail = ""
        self._calls: dict[str, ToolCallRequested] = {}
        self._refused: list[dict[str, Any]] = []
        self._usage = {
            "model_calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
        }
        self._written = False

    def on_event(self, event: Event) -> None:
        if self.events:
            now = datetime.now(UTC).isoformat(timespec="milliseconds")
            self._write({"time": now, **event.model_dump(mode="json")})
        if isinstance(event, TurnEnded):  # the session's own, not a subagent's
            self._stop, self._detail = event.stop_reason, event.detail
        elif isinstance(event, Error):
            self.error = event.message
        event = unwrap(event)
        if isinstance(event, ToolCallRequested):
            self._calls[event.call_id] = event
        elif isinstance(event, PermissionDenied):
            call = self._calls.get(event.call_id)
            self._refused.append(
                {
                    "tool": call.name if call else None,
                    "arguments": call.args if call else {},
                    "reason": event.reason,
                }
            )
        elif isinstance(event, UsageUpdated):
            self._usage["model_calls"] += 1
            for name in ("input_tokens", "output_tokens", "cache_read_tokens"):
                self._usage[name] += getattr(event, name)
            self._usage["cache_write_tokens"] += event.cache_write_tokens

    def begin(self, opened: OpenedSession) -> None:
        """Note which session it is, for a result written when the run is cut short."""
        self._found = {
            "session": opened.id,
            "workspace": opened.info.workspace,
            "model": opened.model,
        }

    async def collect(self, opened: OpenedSession) -> None:
        """Read from the session what the result says about it, before it closes."""
        session, meter = opened.session, opened.meter
        last = session.messages[-1] if session.messages else None
        text = ""
        if last is not None and last.role == "assistant" and last.turn == session.turn:
            text = "".join(b.text for b in last.content if isinstance(b, TextBlock)).strip()
        files: list[dict[str, str]] | None = None  # unknown: there are no checkpoints
        if opened.checkpoints is not None and opened.checkpoints.available:
            try:
                changes = await opened.checkpoints.changes(session.turn)
                files = [{"path": change.path, "status": change.status} for change in changes]
            except Exception as exc:  # the run is over; not knowing is no reason to fail it
                print(f"Couldn't list the files it changed: {exc}", file=sys.stderr)
        priced = not meter.unpriced_models
        waiting = session.waiting
        self._found |= {
            "model": opened.model,
            "text": text,
            "cost_usd": round(meter.turn_dollars, 6) if priced else None,
            "session_cost_usd": round(meter.session_dollars, 6) if priced else None,
            "files": files,
            "waiting": {
                "call_id": waiting.call_id,
                "tool": waiting.tool,
                "arguments": waiting.args,
                "reason": waiting.reason,
            }
            if waiting is not None
            else None,
        }

    def finish(self, exit_code: int) -> None:
        """Write the result, once."""
        if self._written:
            return
        self._written = True
        stop = self._stop
        if stop == "end_turn":
            status = "refused" if exit_code == EXIT_REFUSED else "done"
            self.error = None  # one it recovered from isn't the outcome
        elif stop in ("waiting", "interrupted"):
            status = stop
        else:
            status = "failed"
        result = {
            "type": "result",
            "version": VERSION,
            "status": status,
            "stop_reason": stop,
            "error": self.error or (self._detail or None if status == "failed" else None),
            "session": None,
            "workspace": None,
            "model": None,
            "text": "",
            "cost_usd": None,
            "session_cost_usd": None,
            "files": None,
            "waiting": None,
            **self._found,
            "refused": self._refused,
            "usage": self._usage,
            "seconds": round(time.monotonic() - self.started, 3),
            "exit_code": exit_code,
        }
        self._write(result)

    def _write(self, data: dict[str, Any]) -> None:
        if self.out.closed:
            return
        try:
            # Escaped to ASCII, so no terminal or pipe's encoding can spoil it.
            self.out.write(json.dumps(data) + "\n")
            self.out.flush()
        except BrokenPipeError:
            # Whoever read it has gone, as `| head -1` does. The work still finishes; Python
            # would complain about the pipe once more as it exits, so it gets another.
            os.dup2(os.open(os.devnull, os.O_WRONLY), self.out.fileno())


def run_as_json(output: Output, start: Callable[[JsonRun], int]) -> int:
    """Run `start` with standard output kept for JSON. Returns its exit code."""
    report = JsonRun(sys.stdout, events=output is Output.EVENTS)
    with redirect_stdout(sys.stderr):
        try:
            code = start(report)
        except SystemExit as exc:  # stopped by a signal
            code = exc.code if isinstance(exc.code, int) else 1
            report.finish(code)
            raise
        except BaseException as exc:
            report.error = report.error or f"Zwans failed: {exc}"
            report.finish(1)
            raise
        report.finish(code)
    return code
