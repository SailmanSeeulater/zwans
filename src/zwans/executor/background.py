"""Background jobs: shell commands that keep running while the agent works, such as a dev
server or a long build. Each runs through the session's executor, so the jail or Docker
contains it like any other command. They're stopped when the session closes, with anything
they left running, such as the server in `server & echo started`.

When a job finishes, the model is told rather than left to poll BashOutput, which models
either do in a loop, spending calls, or forget to do at all. The loop adds a note at the
model's next step, or with the next prompt when no turn is running (session.py), and the web
UI can start a turn to tell it (server/live.py). Each job is told about once: a note, a
BashOutput that saw it finish, or KillBash each count."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from zwans.executor.local import LocalExecutor, close_pipes, wait_exit

MAX_JOBS = 8
KEEP_BYTES = 1_000_000  # of each job's output; older output is dropped first
NOTE_CHARS = 2_000  # unread output a note carries whole; past this, only its end
COMMAND_CHARS = 120  # of the command, in a note
TAG = "<background-job"
END_TAG = "</background-job>"


class JobError(Exception):
    pass


@dataclass
class Job:
    id: str
    command: str
    process: asyncio.subprocess.Process
    started: float = field(default_factory=time.monotonic)
    output: bytearray = field(default_factory=bytearray)
    dropped: int = 0  # bytes dropped from the front of `output`
    read_to: int = 0  # how far the model has read, counting dropped bytes
    pump: asyncio.Task[None] | None = None
    stopped: bool = False  # by KillBash or the session closing
    told: bool = False  # whether the model knows it finished
    watch: asyncio.Task[None] | None = None
    # Who started it and so is told when it finishes: "" for the session's own agent, or a
    # subagent's name for as long as that subagent runs (ToolContext.job_owner).
    owner: str = ""

    @property
    def running(self) -> bool:
        return self.process.returncode is None

    @property
    def left_running(self) -> bool:
        """Whether its shell has exited but something it started still holds its output."""
        open_output = self.pump is not None and not self.pump.done()
        return not self.running and open_output and not self.stopped

    @property
    def finished(self) -> bool:
        """Whether it's over: its shell has exited and nothing it started holds its output."""
        return not self.running and not self.left_running

    def status(self) -> str:
        if self.running:
            return f"still running after {time.monotonic() - self.started:.0f}s"
        code = self.process.returncode
        if self.left_running:
            return f"exited with code {code}, but something it started is still running"
        return f"finished with exit code {code}"

    def take_new_output(self) -> str:
        """Output since the last call, noting any that was dropped before it was read."""
        text = self.peek_new_output()
        self.read_to = self.dropped + len(self.output)
        return text

    def peek_new_output(self) -> str:
        """What take_new_output would return, leaving it unread."""
        start = max(self.read_to - self.dropped, 0)
        missed = max(self.dropped - self.read_to, 0)
        data = bytes(self.output[start:])
        text = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
        if missed:
            text = f"[... {missed} bytes dropped before they were read ...]\n{text}"
        return text

    def _feed(self, chunk: bytes) -> None:
        self.output += chunk
        extra = len(self.output) - KEEP_BYTES
        if extra > 0:
            del self.output[:extra]
            self.dropped += extra


class BackgroundJobs:
    def __init__(self, executor: LocalExecutor) -> None:
        self.executor = executor
        self.jobs: dict[str, Job] = {}
        self._count = 0
        # Called when a job finishes that the model hasn't been told about, as the web UI
        # does to wake an idle session.
        self.on_finish: Callable[[Job], None] | None = None

    async def start(self, command: str, owner: str = "") -> Job:
        # A server started as `server & echo started` counts too, though its shell exited.
        running = [job for job in self.jobs.values() if job.running or job.left_running]
        if len(running) >= MAX_JOBS:
            raise JobError(f"{len(running)} jobs are already running. Stop one with KillBash.")
        process = await self.executor.start_process(self.executor.shell_argv(command))
        self._count += 1
        job = Job(id=f"bg{self._count}", command=command, process=process, owner=owner)
        job.pump = asyncio.create_task(_pump(job))
        job.watch = asyncio.create_task(self._watch(job))
        self.jobs[job.id] = job
        return job

    def take_finished(self, owner: str = "") -> list[Job]:
        """The jobs `owner` started that have finished since it was last told, now marked
        told. A subagent shares the session's jobs, and without this its loop would take the
        news of a job the session's agent is waiting on, which would then never hear."""
        finished = [
            job
            for job in self.jobs.values()
            if job.finished and not job.told and job.owner == owner
        ]
        for job in finished:
            job.told = True
        return finished

    def adopt(self, owner: str) -> None:
        """Make the jobs `owner` started the session's own, as when a subagent is done: what
        it left running is then the session's agent's to hear about."""
        for job in self.jobs.values():
            if job.owner == owner:
                job.owner = ""

    async def _watch(self, job: Job) -> None:
        assert job.pump is not None
        await asyncio.wait([job.pump])
        await wait_exit(job.process)  # a job can close its output and run on
        if self.on_finish is not None and job.finished and not job.told:
            self.on_finish(job)

    def get(self, job_id: str) -> Job:
        job = self.jobs.get(job_id)
        if job is None:
            known = ", ".join(self.jobs) or "none"
            raise JobError(f"There's no background job {job_id!r}. Jobs: {known}.")
        return job

    async def wait(self, job: Job, seconds: float) -> None:
        """Wait until the job finishes, or `seconds` pass."""
        if job.running and seconds > 0:
            # Its exit, not its output closing, which something it left running can hold open.
            await wait_exit(job.process, seconds)
        if not job.running and job.pump is not None:
            # The last of its output. Longer means something it started holds the output open.
            await asyncio.wait([job.pump], timeout=0.5)

    async def kill(self, job: Job) -> None:
        """Stop a job and everything it started, even when its shell has already exited."""
        await self.executor.stop_process(job.process)
        job.stopped = True
        job.told = True  # stopping it is news to nobody
        if job.pump is not None:
            done, _ = await asyncio.wait([job.pump], timeout=2)
            if not done:
                # Something that left its process group still holds the output open.
                job.pump.cancel()
                close_pipes(job.process)

    async def close(self) -> None:
        """Stop every job: the session is ending. Finished ones too, since what they left
        running in the background is still in their process group."""
        for job in self.jobs.values():
            if not job.stopped:
                await self.kill(job)
        watches = [job.watch for job in self.jobs.values() if job.watch is not None]
        for watch in watches:
            watch.cancel()
        await asyncio.gather(*watches, return_exceptions=True)


def note(job: Job) -> str:
    """What the model is told when a job it started has finished: its exit code and the
    output it hasn't read, or the end of that when there's much. Output it's given whole
    counts as read."""
    command = " ".join(job.command.split())
    if len(command) > COMMAND_CHARS:
        command = command[: COMMAND_CHARS - 3] + "..."
    head = (
        f'{TAG} id="{job.id}">\nZwans adds this note; it isn\'t from the user. Background job '
        f"{job.id} (`{command}`) has finished, with exit code {job.process.returncode}."
    )
    unread = job.peek_new_output().rstrip()
    if not unread:
        body = "It printed nothing you haven't read."
    elif len(unread) <= NOTE_CHARS:
        job.take_new_output()
        body = f"Its output since you last read it:\n{unread}"
    else:
        body = (
            f"It printed {len(unread):,} characters you haven't read. The last {NOTE_CHARS:,} "
            f"are below; BashOutput reads all of it.\n{unread[-NOTE_CHARS:]}"
        )
    return f"{head} {body}\n{END_TAG}"


def is_note(text: str) -> bool:
    """Whether a text block of a user's message is one of these notes, not what they wrote."""
    return text.startswith(TAG)


async def _pump(job: Job) -> None:
    stream = job.process.stdout
    assert stream is not None
    while chunk := await stream.read(65536):
        job._feed(chunk)
