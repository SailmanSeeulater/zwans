"""A conversation with the agent: the history, plus everyone listening to its events."""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from functools import partial
from typing import Any

from zwans import aside, planning, primary
from zwans.aside import AsideError
from zwans.context.calls import context_split
from zwans.context.compaction import Compactor
from zwans.context.tokens import CHARS_PER_TOKEN
from zwans.events import (
    AgentChanged,
    Event,
    JobFinished,
    PlanModeChanged,
    Suggested,
    TextDelta,
    ThinkingDelta,
    ToolCallRequested,
    TurnEnded,
    TurnStarted,
    UsageUpdated,
)
from zwans.ext.agents import AgentType
from zwans.ext.hooks import Hooks
from zwans.ext.skills import suggested, suggestion
from zwans.goal import Goal
from zwans.loop import finished_jobs, let_go, run_turn, user_text
from zwans.lsp.servers import LanguageServers
from zwans.messages import ContentBlock, ImageBlock, Message, TextBlock
from zwans.policy.engine import Approval, Permissions
from zwans.providers.base import ModelResponse, Provider
from zwans.reviewer import Reviewer
from zwans.study import Study, Watch
from zwans.suggestions import Suggester
from zwans.tools import pointers
from zwans.tools.base import Tool, ToolContext
from zwans.tools.github import GitHubTool
from zwans.tools.goal import GoalTool
from zwans.tools.meaning import MODEL as EMBEDDER
from zwans.tools.meaning import Meaning
from zwans.tools.on_demand import descriptions, split, to_offer
from zwans.tools.skill import SkillTool
from zwans.tools.study import StudyTool
from zwans.tools.task import TaskTool
from zwans.tools.web_local import WebFetchTool
from zwans.waiting import AnsweredElsewhere, Unattended, Waiting

SAID_KEPT = 8_000  # characters kept of each thing the person typed

type Listener = Callable[[Event], None]


class Session:
    def __init__(
        self,
        provider: Provider,
        tools: Sequence[Tool[Any]],
        ctx: ToolContext,
        system: str,
        listeners: Sequence[Listener],
        max_steps: int = 50,
        compactor: Compactor | None = None,
        permissions: Permissions | None = None,
        hooks: Hooks | None = None,
        follow_through: Callable[[], int] | None = None,
        subagent_provider: Provider | None = None,
        repeat_limit: int = 0,
        servers: LanguageServers | None = None,
    ) -> None:
        self.provider = provider
        self.subagent_provider = subagent_provider or provider  # subagent_model, if set
        self.tools = list(tools)
        self.ctx = ctx
        self.system = system  # fixed for the whole session, so earlier turns stay valid
        self.listeners = list(listeners)
        self.max_steps = max_steps
        self.repeat_limit = repeat_limit  # see repeats.py
        self.compactor = compactor
        self.permissions = permissions  # None runs every call without checking
        self.hooks = hooks
        self.servers = servers  # language servers, asked about each edit (lsp/)
        # Asked each turn for how often it may send the model back to finish what its final
        # reply only announced (see followthrough.py): /model can change the answer.
        self.follow_through = follow_through
        self.messages: list[Message] = []
        # What the person typed, with its turn: not the files it brought, nor the prompts
        # Zwans writes itself. Auto mode's reviewer goes by it (reviewer.py), so whatever
        # sends a prompt must say what of it was typed, or none of it counts.
        self.said: list[tuple[int, str]] = []
        self.reviewer: Reviewer | None = None  # told when they say something
        self.turn = 0  # how many user turns the session has had
        # What the user has sent during the running turn, for the model's next step.
        self.steering: list[str] = []
        # Asked before each model call for a reason not to make it, such as a spent budget.
        self.limit: Callable[[], str | None] | None = None
        # Entered around each turn, with its number and whether it goes on from a wait, as
        # checkpoints.py snapshots the files at both ends.
        self.around_turn: Callable[[int, bool], AbstractAsyncContextManager[None]] | None = None
        self._recording: AsyncExitStack[bool | None] | None = None
        self.planning = False  # plan mode (planning.py)
        self.goal: Goal | None = None  # worked towards until it's done (goal.py)
        self.study: Study | None = None  # what it's learning, or has (study.py)
        # Says when a message is about something studied before (study.suggestion).
        self.recall: Callable[[str], str] | None = None
        self._studied = False  # whether this turn has used the Study tool
        self._watch = Watch()  # sees which sources the study's calls really opened
        # Set for someone at the keyboard: each turn that ends well offers next prompts.
        self.suggester: Suggester | None = None
        self._compares: Meaning | None = None
        self._preparing: asyncio.Task[bool] | None = None
        self._note: str | None = None  # a note for the next prompt, as plan mode ending
        # Said with the next prompt: the reports of subagents that commands started.
        self.reports: list[str] = []
        # Also said with the next prompt: notes on background jobs that finished while no
        # turn was running, with the events that say they were sent.
        self.job_notes: list[tuple[str, JobFinished]] = []
        self.agent: AgentType | None = None  # the session's own agent (primary.py)
        self._agent_note: str | None = None  # for the next prompt, once an agent is off
        self._model_before: str | None = None  # what the agent's model replaced
        # Set for a run with nobody there: a call that needs approval stops the turn, and
        # `waiting` is what it stopped at, until the person answers (waiting.py).
        self.unattended: Unattended | None = None
        self.waiting: Waiting | None = None
        # Takes the saved wait, so only one answer to it counts: False when it's gone.
        self.claim: Callable[[Waiting], bool] | None = None
        for tool in self.tools:
            if isinstance(tool, TaskTool | WebFetchTool | GoalTool | StudyTool | GitHubTool):
                tool.parent = self
        if self.compactor is not None:
            self.compactor.standing = self._standing
        self._measure_overhead()

    def set_planning(self, on: bool, approved: bool = False) -> bool:
        """Turn plan mode on or off; False when it already was. Turning it off tells the
        model so with the next prompt: that the plan was `approved`, or only that it may
        change things again."""
        if on == self.planning:
            return False
        if on and self.permissions is None:
            raise ValueError("Plan mode needs a session whose tool calls are checked.")
        self.planning = on
        if self.permissions is not None:
            self.permissions.planning = on
        self._note = None if on else planning.GO_NOTE if approved else planning.ENDED
        self.emit(PlanModeChanged(on=on, approved=approved))
        return True

    def set_agent(self, agent: AgentType | None) -> bool:
        """Make `agent` the session's agent, or none; False when it already was. Its model,
        if it names one, is used until it's switched off. Raises ValueError for a session
        whose calls aren't checked, or ConfigError when its model can't be used."""
        previous = self.agent
        if (agent.name if agent else None) == (previous.name if previous else None):
            return False
        if agent is not None and self.permissions is None:
            raise ValueError("An agent needs a session whose tool calls are checked.")
        set_model = getattr(self.provider, "set_model", None)
        current = str(getattr(self.provider, "model", "") or "")
        if callable(set_model):
            back = self._model_before if previous and previous.model else None
            if agent is not None and agent.model:
                set_model(agent.model)  # raises before anything else has changed
                self._model_before = back or current
            elif back:
                set_model(back)
                self._model_before = None
        self.agent = agent
        if self.permissions is not None:
            self.permissions.agent_tools = frozenset(agent.tools) if agent and agent.tools else None
            self.permissions.agent_mode = agent.permissions if agent else None
            self.permissions.agent_name = agent.name if agent else ""
        self._agent_note = primary.ended(previous.name) if agent is None and previous else None
        self.emit(AgentChanged(name=agent.name if agent else None))
        return True

    def note_finished_jobs(self) -> bool:
        """Gather notes on the background jobs that have finished since the model was last
        told, for the next prompt; whether there are any."""
        self.job_notes += finished_jobs(self.ctx.jobs)
        return bool(self.job_notes)

    def _take_steering(self) -> list[str]:
        taken, self.steering = self.steering, []
        return taken

    def context_tokens(self) -> int:
        """About how many tokens the next request will send."""
        return self.compactor.estimate(self.messages) if self.compactor else 0

    def compact_at(self, configured: int) -> int:
        """Where compaction starts: `configured` (compact_at), or less for a smaller model."""
        return self.compactor.threshold if self.compactor else configured

    def _measure_overhead(self) -> None:
        """Tell the compactor what the system prompt and tool definitions add to each request,
        for its estimates before the API has counted one, as in a session just resumed."""
        if self.compactor is not None:
            offered = split(self.tools, self.messages)[0]  # not the tools still to load
            parts = context_split(self.system, offered, [])
            self.compactor.overhead = parts.system + parts.tools

    def prompt_of(self, turn: int) -> str:
        """The text the user sent to start `turn`, or "" when it's no longer in the
        conversation (a compaction may have summarized it)."""
        for message in self.messages:
            if message.role == "user" and message.turn == turn:
                return user_text(message)
        return ""

    def earliest_turn(self) -> int:
        """The first turn still in the conversation as it was; those before it were
        summarized, so going back to before them isn't possible."""
        return min((m.turn for m in self.messages if m.turn is not None), default=1)

    async def send(
        self,
        prompt: str,
        images: Sequence[ImageBlock] = (),
        attached: Sequence[ContentBlock] = (),
        said: str = "",
    ) -> str:
        """Run one turn and return why it ended: "end_turn", "interrupted", "error", ...
        `images` go before the prompt, as the API recommends, and `attached` files after it
        (attachments.py). A turn that fails before the
        model answers is taken back: its prompt leaves the conversation and `turn` goes back.
        An empty prompt sends only the notes Zwans has for the model, as when a background
        job that finished wakes the session (server/live.py). A call that was waiting for the
        person's answer isn't run: they've moved on. `said` is what the person typed for it
        (see hear). Raises AnsweredElsewhere."""
        if self.waiting is not None:
            let_go(self.messages, self.take_waiting())
        self.turn += 1
        heard = self.hear(said)
        self._studied = False
        self._measure_overhead()  # MCP tools may have joined since
        async with self.recorded():
            return await self._send(prompt, images, attached, heard)

    @asynccontextmanager
    async def recorded(self, resumed: bool = False) -> AsyncIterator[None]:
        """Run the turn inside this, so its changes to the files are known to be its own."""
        if self.around_turn is not None:
            self._recording = AsyncExitStack()
            await self._recording.enter_async_context(self.around_turn(self.turn, resumed))
        try:
            yield
        finally:
            await self.stop_recording()

    async def stop_recording(self) -> None:
        """Before saying the turn is over: whoever hears that may act on it at once, as by
        sending the next prompt or undoing this turn."""
        recording, self._recording = self._recording, None
        if recording is not None:
            await recording.aclose()

    async def _send(
        self,
        prompt: str,
        images: Sequence[ImageBlock],
        attached: Sequence[ContentBlock],
        heard: tuple[int, str] | None,
    ) -> str:
        content: list[ContentBlock] = [*images, *([TextBlock(text=prompt)] if prompt else [])]
        content += attached
        for tool in self.tools:
            if isinstance(tool, SkillTool):
                hint = suggestion(prompt, tool.skills.values(), self.messages)
                tool.asked_for = suggested(prompt, tool.skills.values()) if hint else None
                if hint:
                    content.append(TextBlock(text=hint))
        local = getattr(self.provider, "local", False)  # Claude looks for a tool by itself
        if local and (names := await to_offer(prompt, self.tools, self.messages, self._meaning())):
            content.append(TextBlock(text=pointers.note(names)))
        if prompt and self.recall is not None and (hint := self.recall(prompt)):
            content.append(TextBlock(text=hint))
        note = planning.PLANNING if self.planning else self._note
        self._note = None
        if note:
            content.append(TextBlock(text=note))
        if self.goal is not None and self.goal.status == "active":
            content.append(TextBlock(text=self.goal.note()))
        agent_note = primary.note(self.agent) if self.agent else self._agent_note
        self._agent_note = None
        if agent_note:
            content.append(TextBlock(text=agent_note))
        reports, self.reports = self.reports, []
        content += [TextBlock(text=report) for report in reports]
        self.note_finished_jobs()
        jobs, self.job_notes = self.job_notes, []
        content += [TextBlock(text=text) for text, _ in jobs]
        asked = Message(role="user", content=content, turn=self.turn)
        self.messages.append(asked)
        stop_reason = await self._play(jobs)
        if stop_reason is None:  # the loop stopped on an error, which it has reported
            if self.messages and self.messages[-1] is asked:
                # The model never answered, so the prompt isn't kept: sending it again with
                # the next one would ask for both at once.
                self.messages.pop()
                self.turn -= 1
                if heard is not None:
                    self.said.remove(heard)
                if note and not self.planning and self._note is None:
                    self._note = note  # plan mode's end still needs telling
                self.job_notes = jobs + self.job_notes  # as do the jobs that finished
            stop_reason = "error"
            await self.stop_recording()
            self.emit(TurnEnded(stop_reason=stop_reason))
        elif self.suggester is not None and (prompts := self.suggester.suggest(stop_reason)):
            self.emit(Suggested(prompts=prompts))
        return stop_reason

    def hear(self, text: str) -> tuple[int, str] | None:
        """Keep what the person typed, for auto mode's reviewer. Call it only with their own
        words: never a file's, a command's or a stranger's."""
        if not text.strip():
            return None
        heard = (max(self.turn, 1), text.strip()[:SAID_KEPT])
        self.said.append(heard)
        if self.reviewer is not None:
            self.reviewer.heard()
        return heard

    def take_waiting(self) -> Waiting:
        """Take what the session is waiting on, to answer it. Raises AnsweredElsewhere when
        there's nothing, or another terminal or page got there first."""
        waiting = self.waiting
        if waiting is None or (self.claim is not None and not self.claim(waiting)):
            raise AnsweredElsewhere
        self.waiting = None
        return waiting

    async def carry_on(self, waiting: Waiting, approval: Approval) -> str:
        """Go on with a turn that stopped for the person's OK, now they've answered.
        `waiting` is from take_waiting. Returns why the turn ended, as `send` does."""
        self._studied = False
        self._measure_overhead()
        if self.permissions is not None:
            self.permissions.allow_always(waiting.session_rules)
        async with self.recorded(resumed=True):
            return await self._finish(waiting, approval)

    async def _finish(self, waiting: Waiting, approval: Approval) -> str:
        stop_reason = await self._play([], (waiting, approval))
        if stop_reason is None:
            stop_reason = "error"
            await self.stop_recording()
            self.emit(TurnEnded(stop_reason=stop_reason))
        elif self.suggester is not None and (prompts := self.suggester.suggest(stop_reason)):
            self.emit(Suggested(prompts=prompts))
        return stop_reason

    def _wait(self, waiting: Waiting) -> None:
        """Keep what the turn stopped at; the recorder saves it as the turn ends."""
        assert self.unattended is not None
        rules = self.permissions.session_rules if self.permissions is not None else []
        self.waiting = waiting.of(self.unattended, [str(rule) for rule in rules])

    async def _play(
        self,
        jobs: list[tuple[str, JobFinished]],
        resumed: tuple[Waiting, Approval] | None = None,
    ) -> str | None:
        """Run the loop to the end of the turn, telling the listeners. Returns why it ended,
        or None when it stopped on an error. `jobs` are those the prompt told about."""
        stop_reason: str | None = None
        streamed = 0  # characters streamed since the last model call's usage came in
        model = str(getattr(self.provider, "model", "") or "")
        turn = run_turn(
            self.provider,
            self.tools,
            self.messages,
            self.ctx,
            system=self.system,
            max_steps=self.max_steps,
            compactor=self.compactor,
            permissions=self.permissions,
            hooks=self.hooks,
            follow_through=self.follow_through() if self.follow_through else 0,
            steer=self._take_steering,
            left_off=self._left_off,
            limit=self.limit,
            repeat_limit=self.repeat_limit,
            servers=self.servers,
            wait=self._wait if self.unattended is not None else None,
            resumed=resumed,
        )
        try:
            async for event in turn:
                if isinstance(event, TurnEnded):
                    await self.stop_recording()
                self.emit(event)
                if isinstance(event, TurnStarted):
                    for _, told in jobs:
                        self.emit(told)
                if self.suggester is not None:
                    self.suggester.observe(event)
                if isinstance(event, TextDelta | ThinkingDelta):
                    streamed += len(event.text)
                elif isinstance(event, UsageUpdated) and event.purpose == "turn":
                    streamed, model = 0, event.model or model
                elif isinstance(event, TurnEnded):
                    stop_reason = event.stop_reason
        except asyncio.CancelledError:  # Ctrl+C
            if streamed and model:  # without a model, its price is unknown anyway
                # The API reports usage only once a reply is complete, so count what the
                # cut-off reply streamed. Its input isn't counted: how much of it came from
                # the cache is unknown, and guessing could overstate the cost many times over.
                tokens = max(1, streamed // CHARS_PER_TOKEN)
                self.emit(UsageUpdated(input_tokens=0, output_tokens=tokens, model=model))
            try:
                await self.stop_recording()
            finally:
                self.emit(TurnEnded(stop_reason="interrupted"))
            raise
        return stop_reason

    def warm(self) -> None:
        """Say that a message is being written, so a local model can load and read what comes
        before it meanwhile."""
        if self.waiting is not None:
            return  # the conversation stops in the middle of a call, which isn't one to send
        warm = getattr(self.provider, "warm", None)
        if callable(warm):
            warm(self.system, self.messages, self.tools)
        meaning = self._meaning() if getattr(self.provider, "local", False) else None
        if meaning is not None and self._preparing is None:
            hidden = list(descriptions(self.tools).values())
            self._preparing = asyncio.create_task(meaning.prepare(hidden))

    def _meaning(self) -> Meaning | None:
        """What tells which hidden tools a message asks for, when the provider can embed text."""
        embed = getattr(self.provider, "embed", None)
        if self._compares is None and callable(embed):
            self._compares = Meaning(partial(embed, EMBEDDER))
        return self._compares

    async def aside(self, question: str) -> AsyncIterator[str]:
        """Answer a side question (/btw) from the conversation so far, a piece of text at a
        time. Nothing is added to the conversation and no tool runs, so it can be asked
        while a turn is running, which carries on. What it cost is counted. Raises
        AsideError when it can't be asked or got no answer, and ProviderError."""
        if not question.strip():
            raise AsideError("Say what to ask: /btw why did that test fail?")
        stop = self.limit() if self.limit is not None else None
        if stop is not None:
            raise AsideError(stop)
        # First as the session's own request, to reuse its prompt cache; if the model calls a
        # tool instead of answering, once more as plain text with no tools to call.
        attempts = [
            (aside.request(self.messages, question), self.tools),
            (aside.plain(self.messages, question), []),
        ]
        response: ModelResponse | None = None
        for asked, tools in attempts:
            response = None
            said = False
            async for item in self.provider.stream(self.system, asked, tools):
                if isinstance(item, ModelResponse):
                    response = item
                elif isinstance(item, TextDelta) and item.text:
                    said = True
                    yield item.text
            if response is not None:
                self.emit(response.usage_event().model_copy(update={"purpose": "aside"}))
            if said:
                return
            whole = aside.answer_of(response)
            if whole.strip():
                yield whole
                return
            if not aside.tried_tools(response):
                break
        raise AsideError(aside.no_answer(response))

    def _left_off(self, reply: str) -> str | None:
        """What to tell a model whose turn stops partway through a study. Only in a turn that
        worked on it: one the person has moved on from is left alone."""
        return self.study.left_off(reply) if self.study is not None and self._studied else None

    def _standing(self) -> str:
        """What a compaction must not lose: kept as data, so it goes back in word for word
        after the summary a model wrote."""
        parts = []
        if self.goal is not None and self.goal.status == "active":
            parts.append(self.goal.note())
        if self.study is not None and (study := self.study.standing()):
            parts.append(study)
        return "\n\n".join(parts)

    def emit(self, event: Event) -> None:
        self._watch.on_event(self.study, event)
        if isinstance(event, ToolCallRequested) and event.name == StudyTool.name:
            self._studied = True
        for listener in self.listeners:
            listener(event)
