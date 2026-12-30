"""Sessions running in the server, and everyone watching them.

A live session keeps every event it has emitted, so a client that connects late, such as a
second browser tab or `zwans attach`, starts from the whole conversation and then follows
along. Any client can send the next prompt, answer a permission question, or interrupt the
turn; they all see the result, because it arrives as events.
"""

import asyncio
import contextlib
import logging
import shutil
import sqlite3
import sys
import uuid
from collections.abc import Coroutine, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from zwans import (
    command_runs,
    copies,
    custom_commands,
    following,
    goal,
    planning,
    pricing,
    races,
    redo,
    shipping,
    study,
    transcript,
    usage,
)
from zwans import demo as zwans_demo
from zwans.aside import AsideError
from zwans.budget import parse_dollars
from zwans.checkpoints import Change, CheckpointError, YoursError, listed
from zwans.config import Config, ConfigError
from zwans.events import (
    ContextCompacted,
    Error,
    Event,
    FollowChanged,
    GoalChanged,
    StudyChanged,
    ToolCallRequested,
    ToolResult,
    TurnEnded,
)
from zwans.executor.background import Job, JobError
from zwans.executor.docker import DockerExecutor
from zwans.executor.jail import JailExecutor
from zwans.executor.seatbelt import SeatbeltExecutor
from zwans.loop import gate
from zwans.looping import parse_loop, run_loop
from zwans.mcp.apps import app_result
from zwans.mcp.client import McpError
from zwans.mcp.tokens import TokenStore
from zwans.mcp.tools import login as mcp_login
from zwans.mcp.tools import result_text
from zwans.messages import ContentBlock, ImageBlock, TextBlock, ToolUseBlock
from zwans.policy.engine import Approval, PermissionRequest
from zwans.policy.rules import MODES
from zwans.providers.base import ProviderError
from zwans.providers.catalog import canonical
from zwans.providers.router import ModelRouter, helper
from zwans.pull_branch import FollowError
from zwans.pulls import Pull, PullError
from zwans.runtime import OpenedSession, ProviderFactory, choose_agent, is_chat, open_session
from zwans.server.activity import Activity
from zwans.server.terminal import Terminals
from zwans.store import SessionError, SessionStore, title_of
from zwans.titles import title_model, write_title
from zwans.tools.base import ToolError
from zwans.tools.on_demand import split
from zwans.tools.study import StudyTool
from zwans.waiting import AnsweredElsewhere

log = logging.getLogger(__name__)

type Message = dict[str, Any]

ANSWERS = {"once": Approval.ONCE, "always": Approval.ALWAYS, "no": Approval.NO}


DIFF_CHARS = 400_000  # what the Changes panel is sent of a session's diff
# Turns in a row that background jobs finishing may start before someone sends a message,
# so jobs that keep starting jobs can't run up a bill nobody is watching.
MAX_WAKES = 3
MAX_ASIDES = 3  # side questions (/btw) answered at once in a session


class Busy(Exception):
    """The session is already running a turn."""


SKIPPED = "MCP server skipped: "


class NeedsTrust(Exception):
    """A project's command would run a check nobody has trusted yet."""

    def __init__(self, command: custom_commands.CustomCommand) -> None:
        super().__init__(f"{command.path} runs {command.runs}, and isn't trusted yet.")
        self.command = command


class RewindError(Exception):
    """Going back to before a turn isn't possible; the message says why."""


@dataclass(frozen=True)
class Rewound:
    live: "LiveSession"  # the session reopened before the turn
    undone: list[Change]  # what putting the files back changed
    draft: str  # the undone turn's prompt, to edit and send again


class LiveSession:
    def __init__(
        self,
        opened: OpenedSession,
        warnings: list[str],
        demo: bool = False,
        terminals: Terminals | None = None,
    ) -> None:
        self.opened = opened
        self.warnings = warnings  # MCP servers that didn't start, an untrusted policy, ...
        self.demo = demo  # the scripted replay, with no API calls
        # The server's terminals (server/terminal.py), when it lets the person open them.
        self.terminals = terminals
        self.events: list[Message] = transcript.read(opened.transcript.path)
        self.clients: set[asyncio.Queue[Message]] = set()
        self.turn: asyncio.Task[None] | None = None
        self.pending: dict[str, asyncio.Future[Approval]] = {}
        # The model's question to the person, while it waits for an answer; one at a time.
        self.question: asyncio.Future[str] | None = None
        self._one_question = asyncio.Lock()
        self._titling: asyncio.Task[None] | None = None  # writing its title, after turn one
        self._closing = False  # set by close(), so a steer left unread starts nothing
        # Subagents that commands started (command_runs.py), with each one's command.
        self.background: dict[asyncio.Task[None], str] = {}
        self._logins: dict[str, asyncio.Task[None]] = {}  # sign-ins to MCP servers, by server
        # Side questions (/btw) being answered, by the id the client gave each.
        self._asides: dict[str, asyncio.Task[None]] = {}
        self._wakes = 0  # turns started by background jobs since the last message
        # What its commands print as they run, for the clients; never saved (activity.py).
        self.activity = Activity(self._broadcast)
        self._stopping: set[asyncio.Task[None]] = set()  # jobs the person is stopping
        self.compacting = False  # the older messages are being summarized
        self.follower: following.Follower | None = None  # the pull request it follows, or did
        self._following: asyncio.Task[None] | None = None
        opened.session.listeners.append(self._on_event)
        if opened.session.compactor is not None:
            opened.session.compactor.on_work = self._compaction
        jobs = opened.session.ctx.jobs
        if jobs is not None:
            jobs.on_start = lambda job: self._broadcast(self.status())
            jobs.on_output = self.activity.job_output
            jobs.on_finish = self._job_over
        if opened.session.permissions is not None:
            opened.session.permissions.approver = self.approve
        opened.session.ctx = replace(opened.session.ctx, ask=self.ask, watch=self.activity)

    @property
    def id(self) -> str:
        return self.opened.id

    @property
    def running(self) -> bool:
        return self.turn is not None and not self.turn.done()

    def status(self, commands: bool = True) -> Message:
        """The session as it stands. Without `commands` it reads no files: the list of
        sessions is asked for every few seconds, by every page."""
        info, opened = self.opened.info, self.opened
        return {
            "type": "status",
            "id": info.id,
            "title": info.label or self._first_prompt(),
            "pinned": info.pinned,
            "workspace": info.workspace,
            "model": opened.model,
            "mode": opened.policy.policy.mode,
            "planning": opened.session.planning,  # plan mode: nothing changes until "go"
            # The session's goal (goal.py), worked towards until the model marks it done.
            "goal": opened.session.goal.as_dict() if opened.session.goal else None,
            # What it's learning, or has learned (study.py), and how far along it is.
            "study": opened.session.study.progress() if opened.session.study else None,
            # The pull request it's following, or how that ended (following.py).
            "follow": self.follower.status() if self.follower else None,
            # The session's own agent (primary.py), and the agent types it could be.
            "agent": opened.session.agent.name if opened.session.agent else None,
            "agents": [
                {"name": agent.name, "description": agent.description}
                for agent in opened.agents
                if agent.primary
            ],
            "executor": opened.config.executor,
            "running": self.running,
            "compacting": self.compacting,
            "budget": opened.budget.dollars if opened.budget else None,  # the cap, in $
            # Slash commands from Markdown files, and what's wrong with any that aren't.
            **(self._commands_status() if commands else {}),
            "queued": list(opened.session.steering),  # sent mid-turn, not yet read
            "turns": opened.session.turn,
            "dollars": opened.meter.session_dollars,
            "context_tokens": opened.session.context_tokens(),
            # What nobody has answered yet: permission questions, by call, and the model's
            # own question.
            "waiting_for": [
                *sorted(self.pending),
                *(["question"] if self.question else []),
                *(
                    [waiting.call_id]
                    if (waiting := opened.session.waiting) and waiting.call_id not in self.pending
                    else []
                ),
            ],
            "warnings": self.warnings,
            "demo": self.demo,
            "chat": opened.chat,  # no project and no tools: only a conversation
            "local": self._local(),  # the model runs on this machine, for free
            # Who a stuck local session can hand its task to, when anyone.
            "handoff_model": opened.config.handoff_model if self._local() else None,
            "compact_at": opened.session.compact_at(opened.config.compact_at),
            "redo": self._redo_status(),  # what /redo would bring back, if anything
            "background": sorted(self.background.values()),  # commands' subagents at work
            "jobs": self._jobs_status(),  # background commands, running or over
            "terminal": self.terminal_problem() is None,  # whether one can be opened here
        }

    def _compaction(self, working: bool) -> None:
        self.compacting = working
        self._broadcast(self.status())

    def _jobs_status(self) -> list[Message]:
        jobs = self.opened.session.ctx.jobs
        if jobs is None:
            return []
        return [
            {
                "id": job.id,
                "command": job.command,
                "owner": job.owner,
                "running": job.running,
                "left_running": job.left_running,
                "stopped": job.stopped,
                "exit_code": job.process.returncode,
                "seconds": round(job.seconds, 1),
            }
            for job in jobs.jobs.values()
        ]

    def terminal_problem(self) -> str | None:
        """Why the person can't open a terminal for this session, if they can't."""
        if self.demo:
            return "The demo has no terminal."
        if self.opened.chat:
            return "A chat has no folder to open a terminal in."
        if sys.platform == "win32":
            return "Terminals don't work on Windows yet."
        if self.terminals is None:
            return "Terminals are off for this server."
        return None

    def _redo_status(self) -> Message | None:
        try:
            undone = self.opened.store.last_undone(self.id)
        except sqlite3.ProgrammingError:  # closed: its status is only being said goodbye with
            return None
        if undone is None:
            return None
        return {"turn": undone.turn, "prompt": undone.prompt()}

    def _commands_status(self) -> Message:
        if self.opened.chat:
            return {"commands": [], "command_problems": []}
        found, problems = self.slash_commands()
        return {
            "commands": [command.as_json() for command in found.values()],
            "command_problems": problems,
        }

    def _local(self) -> bool:
        return self.opened.model.partition("/")[0] in pricing.FREE_PROVIDERS

    def _first_prompt(self) -> str:
        for event in self.events:
            if event.get("type") == "turn_started":
                return title_of(str(event.get("prompt", "")))
        return ""

    def subscribe(self) -> tuple[list[Message], asyncio.Queue[Message]]:
        """Everything so far, with streamed text joined up, and a queue for what comes next.
        Nothing happens between the two (there's no await), so no event is missed or seen
        twice."""
        queue: asyncio.Queue[Message] = asyncio.Queue()
        self.clients.add(queue)
        return transcript.joined(self.events), queue

    def unsubscribe(self, queue: asyncio.Queue[Message]) -> None:
        self.clients.discard(queue)

    def prompt(
        self,
        text: str,
        images: list[ImageBlock] | None = None,
        attached: list[ContentBlock] | None = None,
        said: str = "",
    ) -> None:
        """Start a turn, or, while one runs, steer it: the text goes to the model at its next
        step. Anything still unread when the turn ends starts the next one. `attached` are
        the blocks for files uploaded with it (attachments.py). `said` is what the person
        typed for it, if they did (Session.said)."""
        self._wakes = 0
        if self.running:
            if images or attached:
                raise Busy("Files can't be added to a running turn. Wait for it to finish.")
            self.opened.session.steering.append(text)
            self.opened.session.hear(said)
            self._broadcast(self.status())
            return
        self.turn = asyncio.create_task(self._run(text, images or [], attached or [], said))
        self._broadcast(self.status())

    def _wake(self) -> None:
        """When a background job has finished and no turn is running, start one to tell the
        model, so it can carry on without waiting for the person. A running turn tells it
        itself; the terminal chat, waiting at its prompt, tells it with the next message. A
        job the person stopped doesn't start one: the model hears of it with what comes next."""
        session = self.opened.session
        if (
            self.running
            or session.waiting is not None  # it would count as moving on from the question
            or self._closing
            or self.demo
            or not self.opened.config.background_wake
            or self._wakes >= MAX_WAKES
            or (session.limit is not None and session.limit() is not None)
            or session.ctx.jobs is None
            or not session.ctx.jobs.has_news()
            or not session.note_finished_jobs()
        ):
            return
        self._wakes += 1
        self.turn = asyncio.create_task(self._run("", [], []))
        self._broadcast(self.status())

    def _job_over(self, job: Job) -> None:
        """A background job is over: its last output and its end go to the clients, and the
        model is told, by a turn started for it when none runs."""
        self.activity.job_over(job)
        if self._closing:
            return
        self._wake()
        self._broadcast(self.status())

    def stop_job(self, job_id: str) -> None:
        """Stop a background job and everything it started, as the person asked. The model is
        told at its next step or turn; this doesn't start one. Raises JobError."""
        jobs = self.opened.session.ctx.jobs
        if jobs is None:
            raise JobError("This session has no background jobs.")
        job = jobs.get(job_id)
        if job.stopped:
            return
        stopping = asyncio.create_task(self._stop_job(job))
        self._stopping.add(stopping)
        stopping.add_done_callback(self._stopping.discard)

    async def _stop_job(self, job: Job) -> None:
        jobs = self.opened.session.ctx.jobs
        assert jobs is not None
        try:
            await jobs.kill(job, by_person=True)
        except Exception:  # its process was already gone, or a bug: say so rather than lose it
            log.exception("couldn't stop job %s in session %s", job.id, self.id)
        if not self._closing:
            self._broadcast(self.status())

    async def environment(self) -> Message:
        """Where the session runs and with what: its folder and git branch, the sandbox its
        commands run in, its model and mode, its MCP servers and its tools."""
        opened = self.opened
        git: Message | None = None
        if not opened.chat:
            state = await shipping.state(Path(opened.info.workspace))
            if state.repo:
                git = {"branch": state.branch or None, "base": state.base or None}
        session = opened.session
        _, deferred, loaded = split(session.tools, session.messages)
        return {
            "workspace": opened.info.workspace,
            "chat": opened.chat,
            "demo": self.demo,
            "git": git,
            "executor": self._executor_info(),
            "model": opened.model,
            "local": self._local(),
            "mode": opened.policy.policy.mode,
            "mcp": self._mcp_info(),
            "tools": [
                {"name": tool.name, "deferred": tool.name in deferred - loaded}
                for tool in session.tools
            ],
            "terminal": self.terminal_problem() is None,
        }

    def _executor_info(self) -> Message:
        executor = self.opened.executor
        sealed = executor.sealed
        if self.opened.chat:
            return {
                "name": "local",
                "sealed": sealed,
                "network": "n/a",
                "label": "No commands (chat)",
            }
        if isinstance(executor, SeatbeltExecutor):
            name, network, label = "seatbelt", "none", "Seatbelt sandbox, no network"
        elif isinstance(executor, JailExecutor):
            name, network, label = "jail", "none", "Jail, no network"
        elif isinstance(executor, DockerExecutor):
            name, network = "docker", "allowlist"
            label = "Docker container, network through an allowlist"
        else:
            here = "This Mac" if sys.platform == "darwin" else "This computer"
            name, network, label = "local", "full", f"{here}, no sandbox"
        return {"name": name, "sealed": sealed, "network": network, "label": label}

    def _mcp_info(self) -> list[Message]:
        mcp = self.opened.mcp
        if mcp is None:
            return []
        servers = []
        for name in mcp.servers:
            problem = mcp.problems.get(name)
            tools = sorted(
                tool.remote_name
                for (server, _), tool in mcp.tools.items()
                if server == name and "model" in tool.visibility
            )
            servers.append(
                {
                    "name": name,
                    "started": problem is None,
                    "tools": tools,
                    "problem": problem,
                    "sign_in": mcp.sign_in_state(name),  # "signed_in", "needed" or None
                }
            )
        return servers

    async def mcp_login(self, name: str) -> str | None:
        """Start signing in to one of the session's MCP servers, because the person pressed the
        button. Returns the page to open, or None when it's signed in to already, as from the
        terminal, and only had to be started. Raises McpError."""
        mcp, home = self.opened.mcp, self.opened.config.home
        if mcp is None or name not in mcp.servers:
            raise McpError(f"This session has no MCP server named {name}.")
        ready = mcp.sign_in_state(name) == "signed_in" and name in mcp.problems
        if ready and await self._start_mcp(name) is None:
            return None
        if (before := self._logins.pop(name, None)) is not None:
            before.cancel()
        signing_in = mcp_login(name, mcp.servers[name], mcp.env, TokenStore(home))
        try:
            page = await signing_in.begin()
        except BaseException:
            await signing_in.close()
            raise

        async def finish() -> None:
            try:
                await signing_in.finish()
            finally:
                await signing_in.close()
            if name in mcp.problems and (problem := await self._start_mcp(name)) is not None:
                raise McpError(problem)

        task = asyncio.create_task(finish())
        task.add_done_callback(lambda done: done.cancelled() or done.exception())
        self._logins[name] = task
        return page

    async def mcp_login_done(self, name: str) -> None:
        """Wait for a sign-in to end. Raises McpError when it didn't work."""
        task = self._logins.get(name)
        if task is None:
            raise McpError(f"Nobody is signing in to {name}.")
        await asyncio.wait([task])
        if task.cancelled():
            raise McpError("The sign-in was started again, or the session closed.")
        await task

    async def _start_mcp(self, name: str) -> str | None:
        problem = await self.opened.start_mcp(name)
        if problem is None:
            about = tuple(f"{SKIPPED}{name}{end}" for end in (" ", ":"))
            self.warnings = [w for w in self.warnings if not w.startswith(about)]
            self._broadcast(self.status())
        return problem

    def set_model(self, name: str) -> None:
        """Switch the model for the next turns. Raises Busy, or ConfigError when the model
        can't be used (no such provider, or no key for it)."""
        if self.running:
            raise Busy("Wait for the turn to end before switching models.")
        router = self.opened.session.provider
        if not isinstance(router, ModelRouter):
            raise ConfigError("This session's model can't be switched.")
        router.set_model(canonical(name))
        self.opened.model = router.model
        self.opened.store.set_model(self.opened.id, router.model)
        self._broadcast(self.status())

    async def undoable_turns(self) -> list[dict[str, Any]]:
        """The turns that can be gone back to, newest first, each with what it changed."""
        checkpoints, session = self.opened.checkpoints, self.opened.session
        if self.demo or checkpoints is None or not checkpoints.available:
            return []
        earliest = session.earliest_turn()
        turns = []
        for turn in sorted(await checkpoints.turns(), reverse=True):
            if turn > session.turn or 0 < turn - 1 < earliest:
                continue
            changes = await checkpoints.changes(turn)
            turns.append(
                {
                    "turn": turn,
                    "prompt": session.prompt_of(turn),
                    "changes": [{"status": c.status, "path": c.path} for c in changes],
                }
            )
        return turns

    async def undoing(self, turn: int) -> dict[str, Any]:
        """What undoing `turn` and later ones would do to the files now, and which of them
        the person has changed since. Raises CheckpointError."""
        problem = self.undo_problem()
        if problem:
            raise CheckpointError(problem)
        assert self.opened.checkpoints is not None
        undo = await self.opened.checkpoints.undoing(turn)
        return {
            "changes": [{"status": c.status, "path": c.path} for c in undo.changes],
            "yours": undo.yours,
        }

    async def changes(self) -> dict[str, Any]:
        """Every file that has changed since the session began, from its first checkpoint to
        now, each with whose changes they are, and a unified diff of them; Bash's edits
        included. The diff is cut at DIFF_CHARS."""
        checkpoints = self.opened.checkpoints
        if self.demo or self.opened.chat or checkpoints is None or not checkpoints.available:
            return {"changes": [], "diff": "", "cut": False, "problem": self.undo_problem()}
        ledger, now = await checkpoints.ledger()
        changes, diff = await checkpoints.since_start(now)
        cut = len(diff) > DIFF_CHARS
        return {
            "changes": [
                {"status": c.status, "path": c.path, "whose": ledger.whose(c.path)} for c in changes
            ],
            "diff": diff[:DIFF_CHARS] if cut else diff,
            "cut": cut,
            "problem": None,
        }

    async def git(self) -> dict[str, Any]:
        """Where the project's git stands, and a branch, title and body to start shipping
        from."""
        if self.demo or self.opened.chat:
            return {
                "state": shipping.GitState(repo=False, problem="Nothing here to ship.").as_json()
            }
        folder = Path(self.opened.info.workspace)
        state = await shipping.state(folder)
        files, tree = await self._shippable()
        draft = shipping.draft(
            self.opened.info.label or self._first_prompt(),
            [file for file in files if file.whose == "agent"],
            shipping.summary_of(self.events),
        )
        if not state.on_base and state.branch:
            draft["branch"] = state.branch  # carry on with the branch it's on
        return {
            "state": state.as_json(),
            "draft": draft,
            "files": [asdict(file) for file in files],
            "seen": tree,
            "pr": self._followable(state.branch),
        }

    def _followable(self, branch: str) -> dict[str, str] | None:
        """The pull request this session shipped, and what following it would allow."""
        url = following.shipped_by(self.opened.config.home, self.id)
        if not url:
            return None
        allowed = following.consent(branch, following.checks(self.opened))
        limits = f"{following.DEFAULT_ROUNDS} rounds and ${following.DEFAULT_BUDGET:g} at most."
        return {"url": url, "consent": f"{allowed} {limits}"}

    async def ship(
        self,
        branch: str,
        title: str,
        body: str,
        push: bool,
        pull_request: bool,
        paths: Sequence[str] | None = None,
        seen: str = "",
    ) -> shipping.Shipped:
        """Commit `paths` on `branch`, and push it and open a PR, as asked. Without `paths`,
        it's the files only the agent changed. `seen` is the state of the files the person
        was shown: if one of `paths` has changed since, nothing is committed.
        Raises Busy while a turn runs, or ShipError."""
        if self.running:
            raise Busy("Wait for the turn to end before shipping its work.")
        if self.demo or self.opened.chat:
            raise shipping.ShipError("Nothing here to ship.")
        files, _ = await self._shippable()
        chosen = shipping.choose(files, paths)
        if seen:
            assert self.opened.checkpoints is not None
            try:
                since = await self.opened.checkpoints.changed_since(seen)
            except CheckpointError as exc:
                raise shipping.ShipError(f"{exc} Look at the files again.") from exc
            if moved := sorted({file.path for file in chosen} & since):
                raise shipping.ShipError(
                    f"{listed(moved)} changed since you opened this, so nothing was committed. "
                    "Close it and look again."
                )
        shipped = await shipping.ship(
            Path(self.opened.info.workspace),
            chosen,
            branch=branch,
            title=title,
            body=body,
            push=push,
            pull_request=pull_request,
        )
        if shipped.url:
            following.remember(self.opened.config.home, shipped.url, self.id)
        return shipped

    @property
    def is_following(self) -> bool:
        return self._following is not None and not self._following.done()

    async def follow(self, number: int | None, spec: following.FollowSpec) -> None:
        """Follow the pull request `number`, or its branch's, fixing what comes up in turns
        of this session. The person can use the session between them. Raises Busy, or
        FollowError."""
        if self.is_following:
            raise Busy("This session is already following a pull request.")
        if self.demo or self.opened.chat:
            raise FollowError("Nothing here to follow.")
        try:
            pull, view = await Pull.find(Path(self.opened.info.workspace), number)
        except PullError as exc:
            raise FollowError(str(exc)) from exc
        follower = following.Follower(
            self.opened,
            pull,
            view,
            spec,
            as_turn=self._as_turn,
            unattended=True,  # so a question outlives the page, and the server
            answer=lambda waiting: self.approve(waiting.request()),
        )
        await follower.begin()
        self.follower = follower
        self._following = asyncio.create_task(self._follow(follower))
        self._broadcast(self.status())

    def stop_following(self) -> None:
        """Stop following, in the middle of a round too; or, once it's over, put its summary
        away."""
        if self._following is not None and self.is_following:
            self._following.cancel()
        else:
            self.follower = None
            self._broadcast(self.status())

    async def _follow(self, follower: following.Follower) -> None:
        try:
            await follower.run()
        except asyncio.CancelledError:
            pass  # stopped; it has said so
        except Exception as exc:  # a bug: say so rather than lose it
            log.exception("following a pull request failed in session %s", self.id)
            self._on_event(Error(message=f"Zwans failed: {exc}"))
            self.follower = None
        if not self._closing:
            self._broadcast(self.status())

    async def _as_turn(self, work: Coroutine[Any, Any, None]) -> None:
        """Run a follow's round as the session's turn, once the person's own is over and what
        it waits for is answered. Stopping the turn stops the follow."""
        failed: list[BaseException] = []
        done = False

        async def round_() -> None:
            nonlocal done
            try:
                await work
                done = True
            except BaseException as exc:
                failed.append(exc)
                if isinstance(exc, asyncio.CancelledError):
                    raise

        session = self.opened.session
        try:
            while self.running or (
                session.waiting is not None and not (self.follower and self.follower.holding)
            ):
                await asyncio.sleep(0.2)
        except asyncio.CancelledError:
            work.close()
            raise
        self._wakes = 0
        turn = self.turn = asyncio.create_task(self._run_work(round_()))
        self._broadcast(self.status())
        try:
            await asyncio.wait([turn])
        except asyncio.CancelledError:
            turn.cancel()
            await asyncio.wait([turn])
            raise
        if failed:
            raise failed[0]
        if not done:  # stopped before it began
            work.close()
            raise asyncio.CancelledError

    async def _shippable(self) -> tuple[list[shipping.ShipFile], str]:
        """The changed files there are to commit, and the snapshot that says so."""
        checkpoints = self.opened.checkpoints
        if checkpoints is None or not checkpoints.available:
            return [], ""
        ledger, tree = await checkpoints.ledger()
        folder = Path(self.opened.info.workspace)
        return await shipping.shippable(folder, ledger.files, checkpoints.content), tree

    def undo_problem(self) -> str | None:
        """Why turns can't be undone in this session at all, if they can't."""
        checkpoints = self.opened.checkpoints
        if self.demo:
            return "The demo's turns can't be undone; start it again instead."
        if self.opened.chat:
            return "A chat has no files to put back, so its turns can't be undone."
        if checkpoints is None:
            return "Checkpoints are off (checkpoints = false), so turns can't be undone."
        return checkpoints.problem

    def interrupt(self) -> None:
        if self.turn is not None:
            self.turn.cancel()

    def answer(self, call_id: str, answer: str) -> bool:
        if answer not in ANSWERS:
            return False
        session = self.opened.session
        if session.waiting is not None and session.waiting.call_id == call_id and not self.running:
            # A run with nobody there stopped at this (waiting.py): it goes on from here.
            waiting = session.take_waiting()
            self._wakes = 0
            self.turn = asyncio.create_task(
                self._run_work(session.carry_on(waiting, ANSWERS[answer]))
            )
            self._broadcast(self.status())
            return True
        future = self.pending.get(call_id)
        if future is None or future.done():
            return False
        future.set_result(ANSWERS[answer])
        return True

    async def approve(self, request: PermissionRequest) -> Approval:
        """The session's approver: waits until a client answers. The question itself went
        out as a PermissionRequested event just before this is called."""
        future: asyncio.Future[Approval] = asyncio.get_running_loop().create_future()
        self.pending[request.call_id] = future
        self._broadcast(self.status())
        try:
            return await future
        finally:
            self.pending.pop(request.call_id, None)

    async def ask(self, question: str, options: Sequence[str]) -> str | None:
        """The session's asker, for the AskUser tool: waits until a client answers. The
        question itself reaches clients as that tool's call, which is how they show it."""
        async with self._one_question:
            future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
            self.question = future
            self._broadcast(self.status())
            try:
                return await future
            finally:
                self.question = None

    async def app_call(self, server: str, name: str, arguments: dict[str, Any]) -> Message:
        """A tool call from an MCP app's view (mcp/apps.py), answered with the server's
        CallToolResult. It goes through the session's pre_tool hooks and policy as the
        model's calls do, asking the user when the policy says to, and shows in the
        conversation as a call by the view. The model doesn't see it."""
        session = self.opened.session
        mcp = self.opened.mcp
        tool = mcp.app_tool(server, name) if mcp is not None else None
        if tool is None:
            return _app_error(f"The {server} MCP server has no tool named {name} for its views.")
        call = ToolUseBlock(id=f"view_{uuid.uuid4().hex[:12]}", name=tool.name, input=arguments)
        session.emit(ToolCallRequested(call_id=call.id, name=tool.name, args=arguments, by="view"))
        refusal: str | None = None
        if session.hooks is not None:
            blocked = await session.hooks.pre_tool(tool.name, arguments)
            if blocked is not None:
                refusal = f"A pre_tool hook blocked this call: {blocked.message}"
        if refusal is None and session.permissions is not None:
            steps = gate(session.permissions, tool, call, session.ctx, reviewed=False)
            async for step in steps:
                if isinstance(step, str):
                    refusal = step
                elif not isinstance(step, PermissionRequest):  # never: there's someone to ask
                    session.emit(step)
        if refusal is not None:
            session.emit(ToolResult(call_id=call.id, content=refusal, is_error=True))
            return _app_error(refusal)
        try:
            result = await tool.call(arguments)
        except ToolError as exc:
            session.emit(ToolResult(call_id=call.id, content=str(exc), is_error=True))
            return _app_error(str(exc))
        # From a server, so untrusted; but only the view reads it, so the conversation
        # isn't marked as having read untrusted content.
        session.emit(
            ToolResult(
                call_id=call.id,
                content=result_text(result),
                is_error=result.get("isError") is True,
                untrusted=True,
            )
        )
        return app_result(result)

    async def app_read(self, server: str, uri: str) -> Message:
        """A resource an MCP app's view asked its own server for. Raises McpError."""
        if self.opened.mcp is None:
            raise McpError("This session has no MCP servers.")
        return await self.opened.mcp.read_resource(server, uri)

    def answer_question(self, text: str) -> bool:
        if self.question is None or self.question.done() or not text.strip():
            return False
        self.question.set_result(text.strip())
        return True

    async def close(self, keep_terminal: bool = False) -> None:
        """Stop everything it runs. `keep_terminal` leaves the person's terminal running, for
        when it's reopened at once, as after an undo."""
        self._closing = True
        if self._titling is not None:
            self._titling.cancel()
            await asyncio.gather(self._titling, return_exceptions=True)
        if self._following is not None:
            self._following.cancel()
            await asyncio.gather(self._following, return_exceptions=True)
        self.interrupt()
        if self.turn is not None:
            await asyncio.gather(self.turn, return_exceptions=True)
        beside = [*self.background, *self._asides.values(), *self._logins.values()]
        for work in beside:
            work.cancel()
        await asyncio.gather(*beside, return_exceptions=True)
        await asyncio.gather(*self._stopping, return_exceptions=True)
        if self.terminals is not None and not keep_terminal:
            await self.terminals.close(self.id)
        await self.opened.close()
        self.activity.close()

    def aside(self, ident: str, question: str) -> None:
        """Answer a side question (/btw) from the conversation so far, without adding to it.
        A running turn carries on. The answer goes to the clients as it comes, as
        `aside_delta` messages and a closing `aside_done`, each with `ident`; none of it is
        an event of the session, so a page that reloads doesn't see it again. Raises Busy or
        ValueError."""
        if self.demo:
            raise Busy("The demo replays a recorded session, so it can't answer a question.")
        if not ident:
            raise ValueError("A side question needs an id to answer to.")
        if not question.strip():
            raise ValueError("Say what to ask: /btw why did that test fail?")
        if len(self._asides) >= MAX_ASIDES and ident not in self._asides:
            raise Busy("Wait for the side questions already asked to be answered.")
        self.stop_aside(ident)  # asked again under the same id: the new one replaces it
        self._asides[ident] = asyncio.create_task(self._answer_aside(ident, question))

    def stop_aside(self, ident: str) -> None:
        """Stop answering a side question, as when its answer is dismissed half-written."""
        work = self._asides.pop(ident, None)
        if work is not None:
            work.cancel()

    async def _answer_aside(self, ident: str, question: str) -> None:
        done: Message = {"type": "aside_done", "id": ident}
        try:
            async for text in self.opened.session.aside(question):
                self._broadcast({"type": "aside_delta", "id": ident, "text": text})
        except (AsideError, ProviderError) as exc:
            done["error"] = str(exc)
        finally:
            if self._asides.get(ident) is asyncio.current_task():
                del self._asides[ident]
        self._broadcast(done)
        self._broadcast(self.status())  # what it cost is in the total now

    def loop(self, argument: str) -> None:
        """Start /loop: work until a check passes. Raises Busy, or ValueError for an
        argument that can't be read."""
        if self.running:
            raise Busy("Wait for the turn to end, or stop it, before starting a loop.")
        if self.opened.chat or self.demo:
            raise Busy("A loop needs a project to run its check in.")
        spec = parse_loop(argument)
        self.opened.session.hear(f"/loop {argument}")
        work = run_loop(self.opened.session, self.opened.executor, spec)
        self.turn = asyncio.create_task(self._run_work(work))
        self._broadcast(self.status())

    def study(self, topic: str) -> None:
        """/study: have the model learn a topic properly. Raises Busy, or ValueError."""
        if not topic.strip():
            raise ValueError("Say what to study: /study how CRDTs merge text")
        if not any(tool.name == "Study" for tool in self.opened.session.tools):
            raise ValueError("This session can't study: that needs the web tools, and a folder.")
        self.prompt(study.prompt(topic.strip()), said=f"/study {topic.strip()}")

    def keep_study(self) -> None:
        """Keep the finished study as a guide for later sessions: the person's own click, so
        nothing asks again. Raises ValueError."""
        session = self.opened.session
        tool = next((t for t in session.tools if isinstance(t, StudyTool)), None)
        if tool is None or session.study is None or session.study.status != "finished":
            raise ValueError("There's no finished study to keep.")
        try:
            study.keep(tool.home, session.study, tool.today(), tool.session)
        except OSError as exc:
            raise ValueError(f"The guide couldn't be written: {exc}") from exc
        session.emit(StudyChanged(step="keep", study=session.study.progress()))

    def goal(self, argument: str) -> str:
        """/goal: set, pause, resume or clear the session's goal, or set its rounds; a new or
        resumed goal starts its rounds. Returns what /goal alone shows. Raises Busy, or
        GoalError when it can't be done. Pausing or clearing while the rounds run ends them
        once the turn finishes."""
        if self.running and argument.strip().lower() not in ("", "pause", "clear"):
            raise Busy("Wait for the turn to end, or stop it, before changing the goal.")
        if self.demo and argument.strip():
            raise Busy("The demo replays a recorded session, so it can't work on a goal.")
        done = goal.command(self.opened.session, argument)
        if done.run:
            self.turn = asyncio.create_task(self._run_work(goal.run_goal(self.opened.session)))
        self._broadcast(self.status())
        return done.said

    def slash_commands(self) -> tuple[dict[str, custom_commands.CustomCommand], list[str]]:
        """Your slash commands and the project's, read again each time so edits show."""
        workspace = None if self.opened.chat else Path(self.opened.info.workspace)
        config = self.opened.config
        return custom_commands.load(workspace, config.home, builtin_skills=config.builtin_skills)

    def command(self, name: str, argument: str, trusted: bool = False) -> None:
        """Run /<name>, a command from a Markdown file: send its text, or loop until its
        check passes. With `trusted`, a project's check runs and is trusted from now on.
        Raises ValueError for one that doesn't exist, NeedsTrust, or Busy."""
        found, problems = self.slash_commands()
        command = found.get(name)
        if command is None:
            broken = [p for p in problems if p.startswith(f"{name}.md")]
            raise ValueError(broken[0] if broken else f"There's no /{name}.")
        home = self.opened.config.home
        if command.needs_trust(home):
            if not trusted:
                raise NeedsTrust(command)
            command.trust(home)
        try:
            command_runs.check(self.opened, command)
        except ConfigError as exc:
            raise ValueError(str(exc)) from exc
        if command.subagent:
            # In the background: the session takes prompts while the subagent works.
            work = asyncio.create_task(self._run_subagent(command, argument))
            self.background[work] = f"/{name}"
            work.add_done_callback(self._background_done)
            self._broadcast(self.status())
            return
        plain = not (command.check or command.shell or command.agent or command.model)
        if plain:
            typed = f"/{name} {argument}".strip()
            self.prompt(custom_commands.expand(command, argument), said=typed)
            return
        if self.running:
            raise Busy("Wait for the turn to end, or stop it, before running that command.")
        self.turn = asyncio.create_task(self._run_work(self._run_command(command, argument)))
        self._broadcast(self.status())

    async def _expand(self, command: custom_commands.CustomCommand, argument: str) -> str:
        if command.shell:
            return await custom_commands.expand_running(command, argument, self.opened.executor)
        return custom_commands.expand(command, argument)

    async def _run_command(self, command: custom_commands.CustomCommand, argument: str) -> None:
        """Run a command's own commands, then send its text or loop on its check, as its
        agent and on its model when it names them."""
        self.opened.session.hear(f"/{command.name} {argument}".strip())
        task = await self._expand(command, argument)
        session = self.opened.session
        try:
            with command_runs.command_turn(self.opened, command):
                if command.check:
                    spec = custom_commands.loop_spec(command, task)
                    await run_loop(session, self.opened.executor, spec)
                else:
                    await session.send(task)
        except ConfigError as exc:
            session.emit(Error(message=str(exc)))

    async def _run_subagent(self, command: custom_commands.CustomCommand, argument: str) -> None:
        self.opened.session.hear(f"/{command.name} {argument}".strip())
        try:
            task = await self._expand(command, argument)
            await command_runs.run_as_subagent(self.opened, command, task)
        except asyncio.CancelledError:
            pass  # the session is closing
        except ConfigError as exc:
            self._on_event(Error(message=str(exc)))
        except Exception as exc:  # a bug: say so rather than lose it
            log.exception("a command's subagent failed in session %s", self.id)
            self._on_event(Error(message=f"Zwans failed: {exc}"))

    def _background_done(self, work: "asyncio.Task[None]") -> None:
        self.background.pop(work, None)
        if not self._closing:
            self._broadcast(self.status())

    def plan(self, on: bool, task: str = "") -> None:
        """Turn plan mode on, sending `task` when there is one, or off without carrying the
        plan out. Raises Busy."""
        if self.running:
            raise Busy("Wait for the turn to end, or stop it, before changing plan mode.")
        if on and (self.opened.chat or self.opened.session.permissions is None):
            raise Busy("Plan mode needs a project whose tool calls are checked.")
        self.opened.session.set_planning(on)
        if on and task:
            self.prompt(task, said=task)
        else:
            self._broadcast(self.status())

    def set_agent(self, name: str | None) -> None:
        """Work as the agent type called `name` from the next turn, or as none. Raises Busy,
        or ConfigError for a name that isn't one."""
        if self.running:
            raise Busy("Wait for the turn to end, or stop it, before switching agents.")
        if self.opened.chat:
            raise Busy("A chat has no agent types: it has no project.")
        choose_agent(self.opened, name)
        self._broadcast(self.status())

    def set_mode(self, mode: str) -> None:
        """Judge the calls from now on by another mode: read-only, ask or auto, as choosing it
        when the session started would. Takes effect at once, even mid-turn: the next call is
        judged by it. Raises ValueError."""
        chosen = next((m for m in MODES if m == mode), None)
        if chosen is None:
            raise ValueError(f"{mode!r} isn't a mode: read-only, ask or auto.")
        self.opened.policy.policy.mode = chosen
        self._broadcast(self.status())

    def compact(self) -> None:
        """/compact: have the model summarize the older messages now, as it does by itself
        past compact_at. Raises Busy, or ValueError when there's nothing to compact."""
        if self.running:
            raise Busy("Wait for the turn to end, or stop it, before compacting.")
        session = self.opened.session
        if session.compactor is None:
            raise ValueError("This session doesn't compact.")
        if session.waiting is not None:
            raise ValueError("Answer what it's waiting for before compacting.")
        if not session.compactor.can_compact(session.messages):
            raise ValueError("Nothing to compact yet: the conversation is too short.")
        self.turn = asyncio.create_task(self._run_work(self._compact()))
        self._broadcast(self.status())

    async def _compact(self) -> None:
        session = self.opened.session
        if session.compactor is None:
            return
        try:
            events = await session.compactor.compact(session.messages)
        except ProviderError as exc:
            session.emit(Error(message=f"Couldn't compact: {exc}"))
            return
        for event in events:
            session.emit(event)  # the clients show it, and the saved session is rewritten
        if not any(isinstance(event, ContextCompacted) for event in events):
            session.emit(Error(message="The model wrote no summary, so nothing was compacted."))

    def go(self) -> None:
        """Approve the plan: plan mode goes off and the model carries it out. Raises Busy."""
        if self.running:
            raise Busy("Wait for the plan to finish before approving it.")
        if not self.opened.session.set_planning(False, approved=True):
            raise Busy("There's no plan to carry out: plan mode isn't on.")
        self.prompt(planning.GO, said="/go: carry out the plan")

    def set_budget(self, text: str) -> None:
        """Set the spending cap: "2", "$0.50", or "off". Raises ValueError."""
        if self.opened.budget is None:
            raise ValueError("This session has no budget to set.")
        self.opened.budget.dollars = parse_dollars(text)
        self._broadcast(self.status())

    async def _run(
        self,
        text: str,
        images: list[ImageBlock],
        attached: list[ContentBlock],
        said: str = "",
    ) -> None:
        await self._run_work(self.opened.session.send(text, images, attached, said))

    async def _run_work(self, work: Coroutine[Any, Any, object]) -> None:
        ended = False  # rather than being stopped or failing
        try:
            await work
            ended = True
        except asyncio.CancelledError:
            pass  # interrupted; the session has already said so
        except AnsweredElsewhere as exc:
            self._on_event(Error(message=str(exc)))
        except Exception as exc:  # a bug, not a model error: those arrive as events
            log.exception("turn failed in session %s", self.id)
            self._on_event(Error(message=f"Zwans failed: {exc}"))
        finally:
            self.turn = None
            unread = self.opened.session.steering
            if unread and not self._closing:
                # The turn ended before reading them (it errored or was stopped), so they
                # start the next one, as if sent just after it.
                self.opened.session.steering = []
                self.prompt("\n\n".join(unread))
            else:
                if ended:
                    self._wake()  # for a job that finished after the turn last looked
                if not self.running:
                    self._broadcast(self.status())

    def _on_event(self, event: Event) -> None:
        time = datetime.now(UTC).isoformat(timespec="milliseconds")
        message = {"time": time, **event.model_dump(mode="json")}
        self.events.append(message)
        self._broadcast(message)
        if isinstance(
            event, GoalChanged | StudyChanged | FollowChanged
        ):  # their bars show the status's
            self._broadcast(self.status())
        if isinstance(event, TurnEnded) and self._wants_title(event):
            self._titling = asyncio.get_running_loop().create_task(self._write_title())

    def _wants_title(self, event: TurnEnded) -> bool:
        """After the first turn of a real session that finished, once, unless the person has
        named it. A scripted model would spend its script on it, so only a routed one."""
        opened = self.opened
        return (
            opened.config.titles
            and not self.demo
            and self._titling is None
            and opened.session.turn == 1
            and event.stop_reason == "end_turn"
            and not opened.info.name
            and isinstance(opened.session.provider, ModelRouter)
        )

    async def _write_title(self) -> None:
        opened = self.opened
        session = opened.session
        reply = ""
        for message in reversed(session.messages):
            if message.role == "assistant":
                reply = "".join(b.text for b in message.content if isinstance(b, TextBlock))
                if reply:
                    break
        try:
            model = title_model(opened.config.title_model, opened.model)
            provider = helper(session.provider, model)
            title, response = await write_title(provider, session.prompt_of(1), reply)
        except asyncio.CancelledError:
            raise
        except Exception:  # a title is a nicety: the first prompt stays the title
            log.warning("couldn't write a title for session %s", self.id, exc_info=True)
            return
        if title and not opened.info.name and opened.recorder is not None:
            opened.recorder.title = title  # the recorder writes it with every update
            opened.info.title = title
            opened.store.set_title(self.id, title)
        if response is not None:
            session.emit(response.usage_event().model_copy(update={"purpose": "title"}))
        self._broadcast(self.status())

    def _broadcast(self, message: Message) -> None:
        for queue in list(self.clients):
            queue.put_nowait(message)


def _app_error(message: str) -> Message:
    """A failed call, as a view is told: a CallToolResult with isError, as MCP has it."""
    return {"content": [{"type": "text", "text": message}], "isError": True}


@dataclass
class HubSettings:
    config: Config
    env: Mapping[str, str]
    make_provider: ProviderFactory | None = None  # tests replace the model
    demo_pace: float = zwans_demo.PACE  # tests replay the demo at full speed
    terminal: bool = False  # whether the person may open a terminal for a session


class SessionHub:
    """The server's live sessions, by id."""

    def __init__(self, settings: HubSettings) -> None:
        self.settings = settings
        self.live: dict[str, LiveSession] = {}
        self._opening = asyncio.Lock()  # so two clients resuming at once get one session
        self._checking: set[asyncio.Task[None]] = set()  # races' checks, waiting or running
        # The person's terminals, one per session at most, when the server allows them.
        self.terminals = Terminals() if settings.terminal else None

    async def create(
        self, workspace: Path, mode: str | None = None, model: str | None = None
    ) -> LiveSession:
        if not workspace.is_dir():
            raise FileNotFoundError(f"{workspace} isn't a folder")
        return await self._open(workspace=workspace, mode=mode, model=model)

    async def resume(self, id_or_prefix: str, mode: str | None = None) -> LiveSession:
        async with self._opening:
            session_id = self.saved_id(id_or_prefix)
            if session_id in self.live:
                return self.live[session_id]
            return await self._open(workspace=Path("."), resume=session_id, mode=mode)

    async def race(
        self,
        workspace: Path,
        prompt: str,
        models: Sequence[str],
        mode: str | None = None,
        budget: float | None = None,
        agents: Sequence[str | None] = (),
        check: str = "",
    ) -> races.Race:
        """Give `prompt` to each of `models` at once, each in its own copy of `workspace`,
        with `budget` dollars between them when it's set. `agents` gives each side the agent
        type it works as (None or "" for none); `check` is a command run in each side's copy
        once its turn ends, to judge it. Raises FileNotFoundError, RaceError, or ConfigError
        for a model or agent type that can't be used."""
        if budget is not None and not budget > 0:
            raise races.RaceError("A race's budget is more than $0, or none.")
        if not workspace.is_dir():
            raise FileNotFoundError(f"{workspace} isn't a folder")
        if len(models) != len(races.LANES):
            raise races.RaceError(f"A race takes {len(races.LANES)} models.")
        if agents and len(agents) != len(races.LANES):
            raise races.RaceError(
                f"A race takes an agent type for each of its {len(races.LANES)} sides."
            )
        if not prompt.strip():
            raise races.RaceError("Give the models a task.")
        home = self.settings.config.home
        race = races.Race(
            id=races.new_id(),
            prompt=prompt.strip(),
            workspace=str(workspace.resolve()),
            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
            budget=budget,
            check=check.strip(),
        )
        names = [races.agent_name(agent) for agent in agents] or [""] * len(races.LANES)
        folder = home / races.RACES / race.id
        opened: list[LiveSession] = []
        try:
            for letter, model, agent in zip(races.LANES, models, names, strict=True):
                copy = folder / letter
                await asyncio.to_thread(races.copy_project, workspace, copy)
                live = await self.create(copy, mode=mode, model=model)
                opened.append(live)
                if agent:
                    live.set_agent(agent)  # which may bring its own model
                race.lanes.append(
                    races.Lane(
                        model=live.opened.model,
                        folder=str(copy),
                        session_id=live.id,
                        agent=agent,
                    )
                )
        except BaseException:
            for live in opened:
                await self.close(live.id)
            shutil.rmtree(folder, ignore_errors=True)
            raise
        races.save(home, race)
        if budget is not None:
            races.share_budget(budget, [live.opened for live in opened])
        for live in opened:
            live.prompt(race.prompt, said=race.prompt)
            if race.check:
                checking = asyncio.create_task(self._check_when_done(race.id, live))
                self._checking.add(checking)
                checking.add_done_callback(self._checking.discard)
        return race

    async def _check_when_done(self, race_id: str, live: LiveSession) -> None:
        """Once a race's side ends its first turn, run the race's check in its copy."""
        if live.turn is not None:
            await asyncio.wait([live.turn])  # however it ended: stopped and out of money too
        try:
            await self._check_lane(race_id, live)
        except asyncio.CancelledError:
            raise
        except Exception:  # its session closed under it, or the sandbox went away
            log.warning("couldn't check race %s's session %s", race_id, live.id, exc_info=True)

    async def _check_lane(self, race_id: str, live: LiveSession) -> None:
        home = self.settings.config.home
        command = races.load(home, race_id).check
        checked = await races.run_check(live.opened.executor, command)
        race = races.load(home, race_id)  # again: the other side may have saved meanwhile
        for lane in race.lanes:
            if lane.session_id == live.id:
                lane.checked = checked
        races.save(home, race)

    async def check_race(self, race_id: str) -> races.Race:
        """Run a race's check again in each side's copy, as after more turns. Raises
        RaceError, or Busy while either side is working."""
        race = races.load(self.settings.config.home, race_id)
        if not race.check:
            raise races.RaceError("This race has no check to run.")
        sides = [
            self.live.get(lane.session_id) or await self.resume(lane.session_id)
            for lane in race.lanes
        ]
        if any(live.running for live in sides):
            raise Busy("Wait for both sides to finish before checking them.")
        for live in sides:
            await self._check_lane(race_id, live)
        return races.load(self.settings.config.home, race_id)

    def race_status(self, race: races.Race) -> dict[str, Any]:
        """A race as saved, with where each of its sessions stands and what they've cost."""
        lanes: list[dict[str, Any]] = []
        store = SessionStore(self.settings.config.home / "sessions.db")
        try:
            for lane in race.lanes:
                live = self.live.get(lane.session_id)
                if live is not None:
                    status = live.status()
                    lanes.append(
                        {
                            **asdict(lane),
                            "live": True,
                            "running": status["running"],
                            "waiting": bool(status["waiting_for"]),
                            "turns": status["turns"],
                            "dollars": status["dollars"],
                        }
                    )
                    continue
                try:
                    info = store.get(lane.session_id)
                    turns, spent = info.turns, float(info.usage.get("dollars", 0.0))
                except SessionError:
                    turns, spent = 0, 0.0
                lanes.append(
                    {
                        **asdict(lane),
                        "live": False,
                        "running": False,
                        "waiting": False,
                        "turns": turns,
                        "dollars": spent,
                    }
                )
        finally:
            store.close()
        return {
            **race.as_json(),
            "lanes": lanes,
            "dollars": sum(lane["dollars"] for lane in lanes),
        }

    async def keep_race(self, race_id: str, session_id: str) -> list[Change]:
        """Copy what one of a race's sessions changed back into the race's project. Raises
        RaceError, or Busy while that session is working."""
        home = self.settings.config.home
        race = races.load(home, race_id)
        lane = next((lane for lane in race.lanes if lane.session_id == session_id), None)
        if lane is None:
            raise races.RaceError(f"{session_id} isn't one of race {race_id}'s sessions.")
        live = self.live.get(session_id) or await self.resume(session_id)
        if live.running:
            raise Busy("Wait for it to finish before keeping its result.")
        checkpoints = live.opened.checkpoints
        if checkpoints is None or not checkpoints.available:
            raise races.RaceError("Its changes can't be found: checkpoints are off.")
        changes, _ = await checkpoints.since_start()
        kept = await asyncio.to_thread(races.keep, race, lane, changes)
        race.kept = session_id
        races.save(home, race)
        return kept

    async def chat(self, model: str | None = None) -> LiveSession:
        """A new chat: no project folder, and none of Zwans's tools."""
        return await self._open(workspace=Path("."), chat=True, model=model)

    async def demo(self, mode: str | None = None) -> LiveSession:
        """A new demo session, in a fresh copy of the demo project."""
        pace = self.settings.demo_pace
        return await self._open(
            workspace=zwans_demo.copy_project(),
            mode=mode,
            model=zwans_demo.MODEL,
            config=zwans_demo.config(self.settings.config),
            make_provider=lambda _config, _model: zwans_demo.provider(pace),
            demo=True,
        )

    def saved_id(self, id_or_prefix: str) -> str:
        """Raises SessionError if no saved session matches."""
        store = SessionStore(self.settings.config.home / "sessions.db")
        try:
            return store.get(id_or_prefix).id
        finally:
            store.close()

    async def _open(
        self,
        config: Config | None = None,
        make_provider: ProviderFactory | None = None,
        demo: bool = False,
        **kwargs: Any,
    ) -> LiveSession:
        opened = open_session(
            config or self.settings.config,
            self.settings.env,
            make_provider=make_provider or self.settings.make_provider,
            ask_later=True,  # the live session gives it its asker, in LiveSession
            suggest=True,
            page=True,
            **kwargs,
        )
        try:
            _, problems = await opened.start()
        except BaseException:
            await opened.close()
            raise
        warnings = [f"{SKIPPED}{problem}" for problem in problems]
        if opened.mcp is not None:
            for name, problem in opened.mcp.problems.items():
                if opened.mcp.sign_in_state(name) == "needed" and problem in problems:
                    # The page has a button for it, so the command to run is left out.
                    hint = f"{SKIPPED}{name} needs you to sign in. Sign in under Activity."
                    warnings[problems.index(problem)] = hint
        if opened.policy.untrusted is not None:
            warnings.append(
                f"{opened.policy.untrusted} would loosen the policy or run hooks, but it isn't "
                "trusted, so those parts are left out. Trust it from the terminal with `zwans`."
            )
        if demo:
            warnings.insert(0, zwans_demo.NOTE)
        live = LiveSession(opened, warnings, demo, self.terminals)
        self.live[live.id] = live
        return live

    async def rewind(self, session_id: str, turn: int, overwrite: bool = False) -> Rewound:
        """Take back what `turn` and later ones did to the workspace's files, and reopen the
        session with its conversation ending just before it, as /undo and /rewind do in the
        chat. Files the person changed since are kept, unless `overwrite`. Raises KeyError when
        the session isn't open, Busy, YoursError or RewindError."""
        async with self._opening:
            live = self.live[session_id]
            if live.running or live.background or live.is_following:
                raise Busy("Stop the running turn, and wait for subagents, before going back.")
            problem = live.undo_problem()
            if problem:
                raise RewindError(problem)
            session, checkpoints = live.opened.session, live.opened.checkpoints
            assert checkpoints is not None
            if turn > session.turn or turn not in await checkpoints.turns():
                raise RewindError(f"There's no checkpoint from before turn {turn}.")
            earliest = session.earliest_turn()
            if 0 < turn - 1 < earliest:
                raise RewindError(
                    f"Turns before {earliest} were summarized, so the earliest to go back to is "
                    f"{earliest}."
                )
            draft = session.prompt_of(turn)
            opened = live.opened
            try:
                undone = await redo.take_back(
                    opened.store,
                    checkpoints,
                    opened.transcript.path,
                    session_id,
                    turn,
                    overwrite,
                )
            except YoursError:
                raise
            except (CheckpointError, OSError) as exc:
                raise RewindError(f"Couldn't put the files back: {exc}") from exc
            reopened = await self._reopen(live, rewind=turn - 1)
            return Rewound(reopened, undone, draft)

    async def redo(self, session_id: str) -> tuple["LiveSession", redo.Redone]:
        """Bring back what the session's last undo took, files and turns, and reopen it with
        them. Raises KeyError when the session isn't open, Busy, or RedoError."""
        async with self._opening:
            live = self.live[session_id]
            if live.running or live.background or live.is_following:
                raise Busy("Stop the running turn, and wait for subagents, before redoing.")
            opened = live.opened
            redone = await redo.bring_back(
                opened.store, opened.checkpoints, opened.transcript, session_id
            )
            return await self._reopen(live), redone

    async def fork(
        self, session_id: str, turn: int | None = None, files: bool = True
    ) -> tuple["LiveSession", copies.Forked]:
        """A new session from a saved one, up to a turn, opened. Raises Busy while the
        session is working, or CopyError."""
        live = self.live.get(session_id)
        if live is not None and (live.running or live.background):
            raise Busy("Wait for the turn, and any subagents, to finish before forking.")
        forked = await copies.fork(self.settings.config, session_id, turn, files)
        return await self.resume(forked.info.id), forked

    async def _reopen(self, live: "LiveSession", rewind: int | None = None) -> "LiveSession":
        """Close a session and open it again from what's saved, keeping its mode and model."""
        mode, model = live.opened.policy.policy.mode, live.opened.model
        await self.close(live.id, keep_terminal=True)  # the person's shell carries on
        try:
            return await self._open(
                workspace=Path("."), resume=live.id, rewind=rewind, mode=mode, model=model
            )
        except BaseException:
            if self.terminals is not None:  # nothing is open to keep it for
                await self.terminals.close(live.id)
            raise

    async def close(self, session_id: str, keep_terminal: bool = False) -> None:
        live = self.live.pop(session_id, None)
        if live is not None:
            await live.close(keep_terminal)

    async def delete(self, session_id: str) -> None:
        """Delete a saved session for good: its conversation, its transcript and the tool
        output kept for it. An open one is closed first. Raises Busy while it's working, and
        SessionError when there's no such session. The files it changed, and the checkpoints
        that could undo them, stay."""
        live = self.live.get(session_id)
        if live is not None and live.running:
            raise Busy("Stop the turn before deleting the session.")
        await self.close(session_id)  # which already deletes one nothing was said in
        home = self.settings.config.home
        store = SessionStore(home / "sessions.db")
        try:
            try:
                info = store.get(session_id)
            except SessionError:
                if live is None:
                    raise
                info = None
            if info is not None and info.id != session_id:  # only the start of another's id
                raise SessionError(f"No saved session has the id {session_id!r}.")
            if info is not None:
                store.delete(info.id)
        finally:
            store.close()
        usage.archive(home, session_id)  # what it spent stays counted
        (home / "transcripts" / f"{session_id}.jsonl").unlink(missing_ok=True)
        shutil.rmtree(home / "tool-output" / session_id, ignore_errors=True)
        if info is not None and is_chat(info.workspace, home):
            with contextlib.suppress(OSError):
                Path(info.workspace).rmdir()  # a chat's folder is an empty placeholder

    def mark(self, session_id: str, *, name: str | None = None, pinned: bool | None = None) -> None:
        """Rename or pin a saved session, by its exact id. An open one tells its clients.
        Raises SessionError when there's no such session."""
        store = SessionStore(self.settings.config.home / "sessions.db")
        try:
            info = store.get(session_id)
            if info.id != session_id:
                raise SessionError(f"No saved session has the id {session_id!r}.")
            store.mark(session_id, name=name, pinned=pinned)
            info = store.get(session_id)
        finally:
            store.close()
        live = self.live.get(session_id)
        if live is not None:
            live.opened.info.name, live.opened.info.pinned = info.name, info.pinned
            live._broadcast(live.status())

    async def close_all(self) -> None:
        for checking in list(self._checking):
            checking.cancel()
        if self.terminals is not None:  # first, as they're the quickest to go
            await self.terminals.close_all()
        for session_id in list(self.live):
            await self.close(session_id)
