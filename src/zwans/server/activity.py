"""What a session's commands print while they run, on its way to the web UI.

The model gets a command's output only once it's done, as the tool's result. People watching
want to see it as it comes: a test run, a build, a dev server that a background job keeps
running. None of it is an event of the session: it isn't saved or replayed in the backlog,
since the result has it all. A client that connects late is sent the end of each background
job's output instead (`Activity.replays`).

Output arrives in pieces as the pipe gives them, so it's decoded as it comes, keeping a
character split between two pieces whole, and sent at most every INTERVAL seconds per
command, so a chatty command doesn't send thousands of messages.
"""

import asyncio
import codecs
from collections.abc import Callable
from typing import Any

from zwans.executor.background import BackgroundJobs, Job

type Message = dict[str, Any]

INTERVAL = 0.1  # seconds between two messages for one command or job
MAX_TEXT = 16_000  # characters in one message; past this, the middle is skipped
REPLAY_BYTES = 64_000  # of each job's output, for a client that connects late
SKIPPED = "[... {:,} characters skipped ...]\n"


class Stream:
    """One command's or job's output: decoded as it comes, and sent at most every INTERVAL
    seconds, through `send`."""

    def __init__(self, send: Callable[[str], None]) -> None:
        self._send = send
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._pending: list[str] = []
        self._size = 0
        self._timer: asyncio.TimerHandle | None = None
        self._last = 0.0  # when it last sent, by the event loop's clock

    @property
    def held(self) -> int:
        """Bytes at the end that are the start of a character still to come, not yet sent."""
        held: bytes = self._decoder.getstate()[0]
        return len(held)

    def feed(self, chunk: bytes) -> None:
        text = self._decoder.decode(chunk)
        if not text:
            return
        self._pending.append(text)
        self._size += len(text)
        if self._timer is None:
            loop = asyncio.get_running_loop()
            wait = max(0.0, self._last + INTERVAL - loop.time())
            self._timer = loop.call_later(wait, self.flush)

    def flush(self, final: bool = False) -> None:
        """Send what has piled up. `final`: the output has ended, so a character left
        unfinished is sent as a replacement character."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if final:
            rest = self._decoder.decode(b"", final=True)
            if rest:
                self._pending.append(rest)
                self._size += len(rest)
        if not self._pending:
            return
        text = "".join(self._pending)
        self._pending, self._size = [], 0
        if len(text) > MAX_TEXT:
            # Faster than anyone reads. Its start and end matter most, and the whole of it
            # is in the result.
            skipped = len(text) - MAX_TEXT
            text = SKIPPED.format(skipped) + text[-MAX_TEXT:]
        self._last = asyncio.get_running_loop().time()
        self._send(text)

    def close(self) -> None:
        """Stop without sending what's left, as when the session closes."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._pending, self._size = [], 0


class Activity:
    """Passes on the output of a session's commands, foreground and background, as messages
    to its clients through `broadcast`. It's the session's CommandWatcher (tools/base.py)."""

    def __init__(self, broadcast: Callable[[Message], None]) -> None:
        self._broadcast = broadcast
        self._commands: dict[str, Stream] = {}  # by call id, while they run
        self._jobs: dict[str, Stream] = {}  # by job id

    # A foreground command: Bash, from the session's agent or one of its subagents, each call
    # with an id of its own.

    def command_output(self, call_id: str, command: str, chunk: bytes) -> None:
        stream = self._commands.get(call_id)
        if stream is None:
            stream = Stream(
                lambda text: self._broadcast(
                    {"type": "command_output", "call_id": call_id, "command": command, "text": text}
                )
            )
            self._commands[call_id] = stream
        stream.feed(chunk)

    def command_done(self, call_id: str, exit_code: int | None, timed_out: bool) -> None:
        stream = self._commands.pop(call_id, None)
        if stream is not None:
            stream.flush(final=True)  # its last output goes before the news that it ended
        self._broadcast(
            {
                "type": "command_done",
                "call_id": call_id,
                "exit_code": exit_code,
                "timed_out": timed_out,
            }
        )

    # Background jobs.

    def job_output(self, job: Job, chunk: bytes) -> None:
        self._job_stream(job.id).feed(chunk)

    def job_over(self, job: Job) -> None:
        stream = self._jobs.get(job.id)
        if stream is not None:
            stream.flush(final=True)

    def _job_stream(self, job_id: str) -> Stream:
        stream = self._jobs.get(job_id)
        if stream is None:
            stream = Stream(
                lambda text: self._broadcast(
                    {"type": "job_output", "job": job_id, "text": text, "replace": False}
                )
            )
            self._jobs[job_id] = stream
        return stream

    def replays(self, jobs: BackgroundJobs | None) -> list[Message]:
        """For a client about to subscribe: the end of each job's output so far, as one
        message per job that replaces whatever it showed. What has piled up is sent to the
        clients already there first, so the newcomer, which subscribes straight after with no
        await between, sees each byte once."""
        if jobs is None:
            return []
        replays = []
        for job in jobs.jobs.values():
            stream = self._jobs.get(job.id)
            held = 0
            if stream is not None:
                stream.flush()
                held = stream.held  # the start of a character the next message finishes
            end = len(job.output) - held
            data = bytes(job.output[max(0, end - REPLAY_BYTES) : end])
            if end > REPLAY_BYTES or job.dropped:
                data = data.lstrip(bytes(range(0x80, 0xC0)))  # begin on a whole character
            text = data.decode("utf-8", errors="replace")
            replays.append({"type": "job_output", "job": job.id, "text": text, "replace": True})
        return replays

    def close(self) -> None:
        for stream in [*self._commands.values(), *self._jobs.values()]:
            stream.close()
        self._commands.clear()
        self._jobs.clear()
