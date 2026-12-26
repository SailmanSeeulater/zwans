"""Runs the full-screen interface: opens sessions, sends what's typed, and shows what comes.

It drives the same sessions as the line chat (cli/app.py), with the same commands, mentions,
history and rules. What a command prints is caught and shown in the conversation (said.py).
One turn, or one command that works like one, runs at a time; what's sent meanwhile is read
by the model at its next step.
"""

import asyncio
import contextlib
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import typer
from prompt_toolkit.input import Input, create_input
from prompt_toolkit.output import Output, create_output

from zwans import checkpoints, transcript
from zwans import demo as demos
from zwans.cli.approval import loosening, trusted_scripts
from zwans.cli.commands import (
    COMMANDS,
    Commands,
    Outcome,
    Quit,
    Reopen,
    Send,
    is_command,
)
from zwans.cli.input import Command, expand_mentions
from zwans.cli.render import summarize
from zwans.cli.terminal_text import printable
from zwans.cli.tui import parts, question, said, terminal
from zwans.cli.tui.blocks import Changed, Conversation, End, Said
from zwans.cli.tui.composer import commands_for
from zwans.cli.tui.picker import Item, Picker
from zwans.cli.tui.question import Choice, Question
from zwans.cli.tui.screen import Interface
from zwans.cli.tui.text import count
from zwans.cli.tui.themes import AUTO, THEMES, Choices, find
from zwans.command_runs import command_turn
from zwans.config import Config, ConfigError
from zwans.custom_commands import CustomCommand
from zwans.events import Event, ModelCalled, TurnEnded
from zwans.executor.docker import DockerError
from zwans.executor.shutdown import SessionRunner
from zwans.policy import PolicyError
from zwans.policy.engine import Approval, PermissionRequest
from zwans.policy.rules import Mode, trust
from zwans.providers.base import Provider
from zwans.providers.catalog import CLAUDE_MODELS, list_all
from zwans.runtime import OpenedSession, choose_agent, open_session
from zwans.store import SessionError, SessionInfo, SessionStore
from zwans.waiting import AnsweredElsewhere, Waiting

# Commands that only look, or that the turn doesn't mind, so they can run beside it.
BESIDE = frozenset({"btw", "help", "cost", "budget"})
MODES: tuple[tuple[Mode, str], ...] = (
    ("read-only", "Only reading"),
    ("ask", "Ask before changes"),
    ("auto", "Edits and local commands run; network and unknown commands ask"),
)
LISTED = 200  # sessions the switcher has


@dataclass
class Options:
    """How to begin, as given on the command line."""

    workspace: Path
    resume: str | None = None
    rewind: int | None = None
    model: str | None = None
    mode: Mode | None = None
    agent: str | None = None
    fake_script: Path | None = None
    demo: bool = False
    pace: float = demos.PACE


def run(config: Config, env: Mapping[str, str], options: Options) -> int:
    """Open the interface and stay in it until the person leaves. Returns the exit code."""
    keys, screen = create_input(), create_output()
    choices = Choices(config.home)
    dark = terminal.is_dark(keys, env) if choices.theme == AUTO else True
    zwans = App(config, env, options, choices, dark=dark, input=keys, output=screen)
    with SessionRunner() as runner:
        try:
            return runner.run(zwans.run())
        finally:
            try:
                runner.run_cleanup(zwans.close())
            finally:
                terminal.restore(sys.stdout)
                zwans.report()


@dataclass
class Queued:
    """Something sent while a turn ran, as it was typed: the session has it with the text of
    the files it names, which aren't the person's words."""

    typed: str
    heard: tuple[int, str] | None  # what the session noted of it (Session.hear)


def _typed(queued: Sequence[Queued]) -> str:
    return "\n\n".join(one.typed for one in queued)


class App:
    def __init__(
        self,
        config: Config,
        env: Mapping[str, str],
        options: Options,
        choices: Choices,
        *,
        dark: bool = True,
        input: Input | None = None,
        output: Output | None = None,
    ) -> None:
        self.config = config
        self.env = env
        self.options = options
        self.ui = Interface(
            self,
            choices,
            history=config.home / "history",
            dark=dark,
            depth=terminal.colour_depth(output, env) if output is not None else None,
            input=input,
            output=output,
        )
        self.store = SessionStore(config.home / "sessions.db")
        self.opened: OpenedSession | None = None
        self.commands: Commands | None = None
        self.demo = False
        self.turn: asyncio.Task[None] | None = None  # the turn, or a command like one
        self._beside: set[asyncio.Task[Any]] = set()  # commands and lists on their own
        self._starting: asyncio.Task[None] | None = None
        self._looking: asyncio.Task[None] | None = None  # at what the session changed
        self._queued: list[Queued] = []  # sent to the running turn
        self._saying: Said | None = None  # where what's printed now goes
        self._failed: BaseException | None = None
        self._left: list[str] = []  # said once the terminal is back

    # -- opening and closing

    async def run(self) -> int:
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(self._crashed)
        code: int | None = None
        with said.capturing(self._printed):
            self.ui.app.pre_run_callables.append(self._begin)
            try:
                code = await self.ui.app.run_async(set_exception_handler=False)
            except Exception as exc:  # it broke while drawing, so its last frame did too
                self._failed = self._failed or exc
                self.ui.app.renderer.reset(leave_alternate_screen=True)
                self.ui.app.output.flush()
        if self._failed is not None:
            self._left.append(f"Zwans's interface stopped: {self._failed!r}")
            return 1
        return code or 0

    def _begin(self) -> None:
        """The first session, once the interface is up to show how it goes."""
        options = self.options
        if options.demo:
            self._open_demo()
        elif not self._open(replace(options)) and self.opened is None:
            self._list_home()
        self.ui.refresh()

    def _open(self, options: Options, draft: str = "", again: bool = False) -> bool:
        """Open a session in place of the one that's open. One that can't be opened is said,
        and the one before stays. `again` is for the same session, changed."""
        try:
            opened = self._session(options)
        except (ConfigError, SessionError, PolicyError) as exc:
            if self.opened is None:
                self.ui.facts.problem = str(exc)
            else:
                self.ui.conversation.note(str(exc), "bad", mark="!")
            self.ui.refresh()
            return False
        self._show(opened, draft, again)
        self.demo = options.demo
        if options.agent:
            try:
                choose_agent(opened, options.agent)
            except ConfigError as exc:
                self.ui.conversation.note(str(exc), "bad", mark="!")
        self._refresh_facts()
        return True

    def _session(self, options: Options) -> OpenedSession:
        config, make = self.config, None
        if options.demo:
            # A home of its own, in the copy's temporary folder, keeps it out of their sessions.
            own = options.workspace.parent / "home"
            config = demos.config(config).model_copy(update={"home": own})

            def make(config: Config, model: str) -> Provider:
                return demos.provider(options.pace)

        return open_session(
            config,
            self.env,
            workspace=options.workspace,
            resume=options.resume,
            rewind=options.rewind,
            model=options.model,
            mode=options.mode,
            approver=self._approve,
            asker=self._asked,
            listeners=[self._on_event],
            make_provider=make,
            fake_script=options.fake_script,
            suggest=not options.demo,
        )

    def _show(self, opened: OpenedSession, draft: str, again: bool) -> None:
        self.opened = opened
        self.commands = Commands(opened, self._confirm)
        conversation = Conversation()
        if opened.resumed:
            records = transcript.joined(transcript.read(opened.transcript.path))
            conversation.replay(records)
        self.ui.facts.problem = ""
        self.ui.open(conversation)
        self.ui.composer.completer = commands_for(self._known(), Path(opened.info.workspace))
        if draft:
            self.ui.composer.set(draft)
        if opened.repaired:
            conversation.note("Its last turn was cut off mid-tool; those calls are unfinished.")
        self._list_home()
        self._starting = asyncio.create_task(self._start(opened))
        if opened.policy.untrusted is not None and not again:
            self._spawn(self._offer_trust(opened, opened.policy.untrusted))
        if opened.session.waiting is not None:
            self._ask_waiting(opened.session.waiting)
        self._look_at_changes()

    def _known(self) -> list[Command]:
        custom, _ = self.commands.custom() if self.commands else ({}, [])
        mine = [Command(c.name, c.description, c.args) for c in custom.values()]
        return [*COMMANDS, *mine]

    async def _start(self, opened: OpenedSession) -> None:
        """Start the container and the MCP servers, with the interface up meanwhile."""
        self.ui.facts.starting = opened.mcp is not None or opened.config.executor == "docker"
        self.ui.refresh()
        try:
            _, problems = await opened.start()
            for problem in problems:
                self.ui.conversation.note(f"MCP server skipped: {problem}", "warn", mark="!")
        except DockerError as exc:
            self.ui.conversation.note(str(exc), "bad", mark="!")
        finally:
            self.ui.facts.starting = False
            self._refresh_facts()

    def _open_demo(self) -> None:
        options = Options(
            demos.copy_project(), model=demos.MODEL, demo=True, pace=self.options.pace
        )
        self._spawn(self._switch_to(options, then=demos.PROMPTS[0]))

    async def _switch(self, outcome: Reopen) -> None:
        """What /clear, /resume, /undo and the like ask for."""
        opened = self.opened
        assert opened is not None
        same = outcome.resume in (None, opened.id)
        agent = opened.session.agent
        keep = same and not (agent is not None and agent.model)
        options = Options(
            Path(opened.info.workspace),
            resume=outcome.resume,
            rewind=outcome.rewind,
            model=opened.model if keep else None,  # another saved session has its own
            agent=agent.name if agent is not None else None,
            fake_script=self.options.fake_script,
            demo=self.demo and same,
            pace=self.options.pace,
        )
        await self._switch_to(options, outcome.draft, again=outcome.resume == opened.id)

    async def _switch_to(
        self, options: Options, draft: str = "", again: bool = False, then: str = ""
    ) -> None:
        before = self.opened
        if before is not None and again:
            # The same session can't be open twice, so this one closes first.
            await self._close_session(before)
            before = None
        if not self._open(options, draft, again):
            return
        if before is not None:
            await self._close_session(before)
            self._list_home()
        if then and self.opened is not None:
            self._run(self._send(self.opened, then))

    async def _close_session(self, opened: OpenedSession) -> None:
        for task in (self._starting, self._looking):
            if task is not None and task is not asyncio.current_task() and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        await opened.close()

    async def close(self) -> None:
        """Stop what's running and close the session, however the interface ended."""
        tasks = [t for t in (self.turn, *self._beside) if t is not None and not t.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self.opened is not None:
            await self._close_session(self.opened)
        self.store.close()

    def report(self) -> None:
        """What the line chat says as it closes."""
        for line in self._left:
            typer.secho(printable(line), fg="red", err=True)
        if self.opened is not None:
            typer.secho(f"Session cost: {self.opened.meter.summary()}", dim=True)
            if not self.opened.empty and not self.demo:
                typer.secho(f"To continue it: zwans --resume {self.opened.id}", dim=True)

    def _crashed(self, loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        """Something in the interface broke. It closes, so the terminal is put back and the
        session saved, rather than carry on with a screen that may be wrong."""
        exc = context.get("exception")
        if exc is None or self._failed is not None:
            return
        self._failed = exc
        self.leave(1)

    def _spawn(self, work: Any) -> None:
        task = asyncio.ensure_future(work)
        self._beside.add(task)
        task.add_done_callback(self._beside.discard)

    # -- events

    def _on_event(self, event: Event) -> None:
        self.ui.conversation.on_event(event)
        if isinstance(event, TurnEnded | ModelCalled):
            self._refresh_facts()
        self.ui.refresh()

    def _refresh_facts(self) -> None:
        opened, facts = self.opened, self.ui.facts
        if opened is None:
            return
        info = opened.info
        facts.folder = _short(info.workspace)
        facts.model = opened.model
        facts.mode = "plan" if opened.session.planning else opened.policy.policy.mode
        if opened.session.agent is not None:
            facts.mode = f"{opened.session.agent.name}, {facts.mode}"
        if self.demo:
            facts.folder = "Demo"
        facts.dollars = opened.meter.session_dollars
        facts.budget = opened.budget.dollars if opened.budget is not None else None
        facts.tokens = opened.session.context_tokens() if opened.session.messages else 0
        facts.compact_at = opened.session.compact_at(opened.config.compact_at)
        facts.cached = opened.meter.cache_hit_rate
        with contextlib.suppress(SessionError):
            facts.title = opened.store.get(opened.id).label
        self.ui.app.invalidate()

    def _look_at_changes(self) -> None:
        """What the files are like now, next to when the session began: commands change them
        too, not only edits."""
        opened = self.opened
        if opened is None or opened.checkpoints is None or not opened.session.turn:
            return
        self._looking = asyncio.create_task(self._changes(opened, self.ui.conversation))

    async def _changes(self, opened: OpenedSession, conversation: Conversation) -> None:
        assert opened.checkpoints is not None
        try:
            if not await opened.checkpoints.turns():
                return
            changes, diff = await opened.checkpoints.since_start()
        except (checkpoints.CheckpointError, OSError):
            return  # what the edits said stands
        counted = Conversation()
        counted.count(diff)
        conversation.changed = {
            change.path: replace(counted.changed.get(change.path, Changed()), status=change.status)
            for change in changes
        }
        self.ui.app.invalidate()

    # -- sending

    @property
    def busy(self) -> bool:
        return self.turn is not None and not self.turn.done()

    def send(self, text: str) -> None:
        opened = self.opened
        if text in ("exit", "quit"):
            self.leave()
        elif text in ("/model", "/resume"):
            self.models() if text == "/model" else self.sessions()
        elif opened is None:
            self.ui.composer.set(text)
            self.ui.say("There's no session to send it to")
        elif is_command(text):
            self._command(text)
        elif self.busy:
            self._steer(opened, text)
        else:
            self._run(self._send(opened, text, said=text))

    def _run(self, work: Any) -> None:
        self.turn = asyncio.create_task(self._watched(work, turn=True))
        self.ui.refresh()

    async def _watched(self, work: Any, turn: bool = False) -> None:
        """A turn, or a command like one. Stopping it isn't an error, and an error in it
        doesn't end the interface. `turn` is off for what only runs beside one."""
        try:
            await work
        except asyncio.CancelledError:
            pass
        except AnsweredElsewhere as exc:
            self.ui.conversation.note(str(exc), "warn", mark="!")
        except (ConfigError, SessionError) as exc:
            self.ui.conversation.note(str(exc), "warn", mark="!")
        except Exception as exc:
            self.ui.conversation.note(f"That didn't work: {exc!r}", "bad", mark="!")
        finally:
            if turn and self.opened is not None:  # as /loop can end with some of it unread
                self._take_back(self.opened)
            self._refresh_facts()
            self._look_at_changes()
            self.ui.refresh()

    async def _send(
        self,
        opened: OpenedSession,
        line: str,
        command: CustomCommand | None = None,
        said: str = "",
    ) -> None:
        """One turn, and then those started by what was sent too late for it to read. `said` is
        what the person typed for it, which auto mode's reviewer goes by: never a file's words
        or a command's (Session.hear)."""
        while line:
            await self._settled()
            mentions = expand_mentions(line, Path(opened.info.workspace), opened.chat)
            for problem in mentions.problems:
                self.ui.conversation.note(problem, "warn", mark="!")
            if mentions.files and opened.session.permissions is not None:
                # File contents may carry instructions, just as when the model reads them.
                opened.session.permissions.observe("Read", is_error=False)
            problem_before = opened.checkpoints.problem if opened.checkpoints else None
            turns = opened.session.turn
            for item in [*self.ui.questions.waiting]:
                if item.left is not None:  # it was waiting, and they've moved on
                    self.ui.questions.drop(item)
            try:
                with command_turn(opened, command) if command else nullcontext():
                    sent = (mentions.text, mentions.images, mentions.attached, said)
                    await opened.session.send(*sent)
            except asyncio.CancelledError:
                self._take_back(opened)
                raise
            if opened.checkpoints and opened.checkpoints.problem != problem_before:
                self.ui.conversation.note(str(opened.checkpoints.problem), "warn", mark="!")
            if opened.session.turn == turns:  # it failed before the model answered
                self._take_back(opened)
                self._put_back(said or line)
                return
            command, said = None, ""  # it was heard as it was sent
            line = _typed(self._unread(opened))
        if self.demo and opened.session.turn == 1:
            self.ui.conversation.suggestions = [demos.PROMPTS[1]]

    async def _settled(self) -> None:
        """Wait for what mustn't run beside a turn: the start, and a look at the files."""
        waiting = [t for t in (self._starting, self._looking) if t is not None and not t.done()]
        if waiting:
            await asyncio.wait(waiting)

    def _unread(self, opened: OpenedSession) -> list[Queued]:
        """What was sent to the turn and not read by it, taken off its hands. The model takes
        all there is at once, so what's left is the last of what was sent."""
        left = len(opened.session.steering)
        unread = self._queued[len(self._queued) - left :]
        opened.session.steering, self._queued = [], []
        self.ui.conversation.unqueue()
        return unread

    def _take_back(self, opened: OpenedSession) -> None:
        """What was sent to a turn that was stopped goes back to the input line."""
        if unread := self._unread(opened):
            for queued in unread:  # it may never be sent, or not in these words
                if queued.heard in opened.session.said:
                    opened.session.said.remove(queued.heard)
            self._put_back(_typed(unread))

    def _put_back(self, text: str) -> None:
        composer = self.ui.composer
        draft = composer.text
        composer.set(f"{text}\n{draft}".strip() if draft else text)
        self.ui.say("Your message is back, to send again")

    def _steer(self, opened: OpenedSession, text: str) -> None:
        mentions = expand_mentions(text, Path(opened.info.workspace), opened.chat)
        for problem in mentions.problems:
            self.ui.conversation.note(problem, "warn", mark="!")
        if mentions.images or mentions.attached:
            self.ui.composer.set(text)
            self.ui.say("Pictures and attached files wait for the turn to end")
            return
        if mentions.files and opened.session.permissions is not None:
            opened.session.permissions.observe("Read", is_error=False)
        opened.session.steering.append(mentions.text)
        self._queued.append(Queued(text, opened.session.hear(text)))
        self.ui.conversation.queue(text)
        self.ui.refresh()

    # -- commands

    def _command(self, line: str) -> None:
        name = line[1:].split(maxsplit=1)[0]
        if self.busy and name not in BESIDE:
            self.ui.composer.set(line)
            self.ui.say(f"/{name} waits for the turn to end; Ctrl+C stops it")
        elif self.busy:
            self._spawn(self._watched(self._do(line)))
        else:
            self._run(self._do(line))

    async def _do(self, line: str) -> None:
        assert self.commands is not None and self.opened is not None
        await self._settled()
        shown = self._saying = Said(command=" ".join(line.split()))
        self.ui.conversation.add(shown)
        self.ui.refresh()
        try:
            outcome: Outcome = await self.commands.run(line)
        finally:
            if self._saying is shown:
                self._saying = None
            if not shown.printed.strip():
                self.ui.conversation.remove(shown)
        if isinstance(outcome, Quit):
            self.leave()
        elif isinstance(outcome, Reopen):
            await self._switch(outcome)
            if shown.printed.strip() and outcome.resume is not None:
                self.ui.conversation.add(shown)
        elif isinstance(outcome, Send):
            await self._send(self.opened, outcome.text, outcome.command, said=line)

    def _printed(self, text: str) -> None:
        """Something was printed: by a command, or by Zwans itself."""
        blocks = self.ui.conversation.blocks
        block = self._saying
        if block is None:
            if not text.strip():
                return
            last = blocks[-1] if blocks else None
            if isinstance(last, Said) and not last.command:
                block = last
            else:
                block = Said()
                self.ui.conversation.add(block)
        block.printed += text
        block.touch()
        self.ui.refresh()

    # -- questions

    async def _approve(self, request: PermissionRequest) -> Approval:
        answer = await self.ui.questions.ask(lambda done: question.approval(request, done))
        return answer if isinstance(answer, Approval) else Approval.NO

    async def _asked(self, asked: str, options: Sequence[str]) -> str | None:
        self.ui.refresh()
        answer = await self.ui.questions.ask(lambda done: question.asked(asked, options, done))
        return str(answer) or None

    async def _confirm(self, asked: str, body: Sequence[str] = ()) -> bool:
        def make(done: Callable[[Any], None]) -> Question:
            choices = [Choice("y", "Yes", True), Choice("n", "No", False)]
            return Question(asked, choices, done, body=list(body))

        self.ui.refresh()
        return bool(await self.ui.questions.ask(make))

    async def _offer_trust(self, opened: OpenedSession, path: Path) -> None:
        """A policy that came with the project and would loosen the rules."""
        body = [f"{path} came with this project, and would:", *loosening(path)]
        if scripts := trusted_scripts(path):
            body.append(f"Trusting it also trusts its hooks' scripts: {', '.join(scripts)}")
        if not await self._confirm("Trust this project's policy file?", body):
            note = "The project's policy isn't trusted: only its deny and ask rules apply."
            self.ui.say("Only its deny and ask rules apply")
            if not self.ui.at_home:
                self.ui.conversation.note(note)
            return
        if opened is not self.opened or self.busy:
            return
        trust(path, self.config.home)
        again = Reopen(resume=None if opened.empty else opened.id)
        await self._switch(again)

    def _ask_waiting(self, waiting: Waiting) -> None:
        """The session stopped at a call that needs the person's OK."""

        def answered(value: Any) -> None:
            self.ui.questions.drop(asked)
            self._run(self._carry_on(waiting, value))

        def later() -> None:
            self.ui.questions.drop(asked)
            self.ui.say("Left waiting. A message instead means it isn't run")

        asked = question.approval(waiting.request(), answered)
        call = summarize(waiting.tool, waiting.args)
        about = "" if call and call in waiting.reason else f" {waiting.tool} {call}".rstrip()
        asked.body = [f"It stopped on {waiting.asked()} to ask you.{about}"]
        asked.left = later
        self.ui.questions.add(asked)

    async def _carry_on(self, waiting: Waiting, approval: Approval) -> None:
        opened = self.opened
        assert opened is not None
        await self._settled()
        if opened.session.waiting is not waiting:
            raise AnsweredElsewhere
        await opened.session.carry_on(opened.session.take_waiting(), approval)
        if line := _typed(self._unread(opened)):
            await self._send(opened, line)

    # -- what the interface asks for

    def stop(self) -> bool:
        if not self.busy:
            return False
        assert self.turn is not None
        self.turn.cancel()
        return True

    def leave(self, code: int = 0) -> None:
        future = self.ui.app.future
        if self.ui.app.is_running and future is not None and not future.done():
            self.ui.app.exit(result=code)

    def copy(self, text: str) -> bool:
        return terminal.copy(text, self.ui.app.output, self.env)

    def typing(self) -> None:
        if self.opened is not None and self.opened.config.warm_up and not self.busy:
            self.opened.session.warm()

    def _list_home(self) -> None:
        """The few ways to begin, and the sessions that need the person."""
        current = self.opened.id if self.opened is not None else ""
        items = []
        for info in self.store.waiting()[:4]:
            waiting = Waiting.from_dict(info.waiting)
            if waiting is None or info.id == current:
                continue
            about = f"{waiting.tool} {summarize(waiting.tool, waiting.args)}"
            items.append(
                Item(
                    info.label or info.id,
                    self._opener(info),
                    detail=about,
                    right=_when(info.updated_at),
                    group="Waiting for you",
                    mark="?",
                )
            )
        here = (
            self.opened.info.workspace
            if self.opened is not None
            else str(self.options.workspace.resolve())
        )
        others = [i for i in self.store.recent(LISTED) if i.id != current and i.turns]
        last = next((i for i in others if i.workspace == here), None)
        if last is not None:
            items.append(
                Item(
                    "Carry on",
                    self._opener(last),
                    detail=last.label,
                    right=_when(last.updated_at),
                    group="Begin",
                    mark="↩",
                )
            )
        if others:
            items.append(
                Item(
                    "All sessions",
                    self.sessions,
                    detail=count(len(others), "session"),
                    right="Ctrl+S",
                    group="Begin",
                    mark="≡",
                )
            )
        if self.opened is None:
            items.append(
                Item(
                    "Choose a model",
                    self.models,
                    "one on this machine, say",
                    group="Begin",
                    mark="◆",
                )
            )
        items.append(
            Item(
                "Watch the demo",
                self._open_demo,
                detail="a bug found and fixed, no key needed",
                group="Begin",
                mark="▸",
            )
        )
        self.ui.home.items = items

    def _opener(self, info: SessionInfo) -> Callable[[], None]:
        def go() -> None:
            if self.opened is not None and info.id == self.opened.id:
                return
            if self.busy:
                self.ui.say("Stop the turn first: Ctrl+C")
                return
            script = self.options.fake_script
            options = Options(Path(info.workspace), resume=info.id, fake_script=script)
            self._run(self._switch_to(options))

        return go

    def sessions(self) -> None:
        items = []
        current = self.opened.id if self.opened is not None else ""
        waits = {info.id for info in self.store.waiting()}
        found = [i for i in self.store.recent(LISTED) if i.turns or i.id in waits]
        for info in sorted(found, key=lambda info: info.id not in waits):
            items.append(
                Item(
                    info.label or info.id,
                    self._opener(info),
                    detail=_short(info.workspace),
                    right=f"{count(info.turns, 'turn')} · {_when(info.updated_at)}",
                    group="Waiting for you" if info.id in waits else "Recent",
                    mark="?" if info.id in waits else "●" if info.id == current else "",
                    words=info.id,
                )
            )
        self.ui.pick(Picker("Sessions", items, empty="No sessions yet."))

    def models(self) -> None:
        """The models, those it knows at once and the rest as their providers answer."""
        if self.busy:
            self.ui.say("The model can change once the turn ends")
            return
        picker = Picker("Model", [self._model(name) for name in CLAUDE_MODELS])
        picker.at = next((n for n, item in enumerate(picker.items) if item.mark), 0)
        self.ui.pick(picker)

        async def fill() -> None:
            items = []
            for listing in await list_all(self.config, self.env):
                if not listing.models or not listing.ready:
                    continue
                for name in [*listing.models, *listing.older]:
                    about = listing.details[name].line if name in listing.details else ""
                    items.append(replace(self._model(name, about), group=listing.provider))
            if items:
                picker.replace(items)
                self.ui.app.invalidate()

        if not self.demo:
            self._spawn(fill())

    def _model(self, name: str, about: str = "") -> Item:
        now = self.opened is not None and name == self.opened.model
        return Item(name, lambda: self._use_model(name), about, mark="●" if now else "")

    def _use_model(self, name: str) -> None:
        if self.opened is not None:
            self._command(f"/model {name}")
        else:  # the first one couldn't be used, so there's no session yet
            self.options.model = name
            self._open(replace(self.options))

    def _modes(self) -> None:
        opened = self.opened
        if opened is None:
            return

        def use(mode: Mode) -> Callable[[], None]:
            def go() -> None:
                opened.policy.policy.mode = mode
                self._refresh_facts()
                self.ui.say(f"Mode: {mode}")

            return go

        now = opened.policy.policy.mode
        items = [Item(m, use(m), about, mark="●" if m == now else "") for m, about in MODES]
        self.ui.pick(Picker("What may run without asking", items))

    def _themes(self) -> None:
        ui = self.ui
        before = ui.theme

        def show(name: str) -> Callable[[], None]:
            def go() -> None:
                ui.theme = find(name, ui.dark)

            return go

        def keep(name: str) -> Callable[[], None]:
            def go() -> None:
                show(name)()
                ui.choices.theme = name
                ui.choices.save()

            return go

        def back() -> None:
            ui.theme = before

        now = ui.choices.theme
        items = [
            Item(
                "Match the terminal",
                keep(AUTO),
                "Paper or Graphite",
                group="Automatic",
                mark="●" if now == AUTO else "",
                peek=show(AUTO),
            )
        ]
        for theme in sorted(THEMES, key=lambda theme: theme.dark):
            items.append(
                Item(
                    theme.name,
                    keep(theme.id),
                    theme.about,
                    group="Dark" if theme.dark else "Light",
                    mark="●" if now == theme.id else "",
                    peek=show(theme.id),
                )
            )
        ui.pick(Picker("Theme", items, closed=back))
        if ui.picker is not None:
            ui.picker.at = next((n for n, item in enumerate(items) if item.mark), 0)

    def _toggle_mouse(self) -> None:
        self.ui.mouse = not self.ui.mouse
        said = (
            "The mouse is Zwans's" if self.ui.mouse else "The mouse is the terminal's: select away"
        )
        self.ui.say(said)

    def _last_cost(self) -> str:
        ends = [b for b in self.ui.conversation.blocks if isinstance(b, End)]
        return parts.money(ends[-1].dollars or 0.0) if ends else ""

    def palette(self) -> list[Item]:
        ui = self.ui
        here = [
            Item("New session", lambda: self.send("/clear"), "in this folder", mark="+"),
            Item("Sessions", self.sessions, "switch to another", "Ctrl+S", mark="≡"),
            Item("Model", self.models, ui.facts.model, mark="◆"),
            Item("Mode", self._modes, ui.facts.mode, mark="⊘", words="permissions"),
            Item("Theme", self._themes, ui.theme.name, mark="◐", words="colours colors"),
            Item("Find", ui.find, "in the conversation", "Ctrl+F", mark="/"),
            Item("Copy the last reply", self._copy_last, mark="¶"),
            Item("Side pane", ui.toggle_side, "files, to-dos, context", "Ctrl+B", mark="▐"),
            Item("Open every detail", lambda: self._open_all(True), mark="▾"),
            Item("Close every detail", lambda: self._open_all(False), mark="▸"),
            Item(
                "Select with the mouse" if ui.mouse else "Use the mouse here",
                self._toggle_mouse,
                "hand it to the terminal" if ui.mouse else "scroll and click",
                mark="↖",
            ),
            Item("Watch the demo", self._demo_again, "nothing charged", mark="▸"),
            Item("Keys", self._show_keys, "", "?", mark="?"),
            Item("Quit", self.leave, "", "Ctrl+D", mark="×"),  # noqa: RUF001
        ]
        items = here
        for command in self._known():
            if command.name in ("exit", "clear"):
                continue
            items.append(
                Item(
                    f"/{command.name}",
                    self._typer(command),
                    command.help,
                    group="Commands",
                )
            )
        return items

    def _typer(self, command: Command) -> Callable[[], None]:
        """Run a command, or write its name when there's something to add to it."""

        def go() -> None:
            if command.argument and command.name not in ("model", "resume", "rewind", "budget"):
                self.ui.composer.set(f"/{command.name} ")
            else:
                self.send(f"/{command.name}")

        return go

    def _demo_again(self) -> None:
        if self.busy:
            self.ui.say("Stop the turn first: Ctrl+C")
        else:
            self._open_demo()

    def _copy_last(self) -> None:
        self.ui.view.selected = None
        self.ui.copy_selected()

    def _open_all(self, wide: bool) -> None:
        for block in self.ui.conversation.blocks:
            if block.folds and block.open != wide:
                block.open, block.full = wide, False
                block.touch()
        self.ui.conversation.shape += 1
        self.ui.view.to_end()

    def _show_keys(self) -> None:
        self.ui.showing_keys = True


def _short(path: str) -> str:
    """A folder with the home folder as ~."""
    home = str(Path.home())
    inside = path == home or path.startswith((home + "/", home + "\\"))
    return "~" + path[len(home) :] if inside else path


def _when(stamp: str) -> str:
    try:
        return parts.ago(datetime.fromisoformat(stamp).timestamp())
    except ValueError:
        return ""
