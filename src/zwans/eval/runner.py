"""Runs eval tasks: each attempt gets a fresh copy of a task's repo, the agent works on it,
then the task's check decides whether it passed.

Each attempt works in its own temporary folder, named so it says nothing about the task;
the executor decides where its commands run (this machine, Docker, the jail or Seatbelt).
"""

import asyncio
import contextlib
import tempfile
import time
import tomllib
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from zwans.config import Config
from zwans.context.compaction import Compactor
from zwans.context.instructions import load_instructions
from zwans.eval.guard import AnswerGuard, answer_markers
from zwans.eval.injection import CarefulUser, PlantedActions
from zwans.eval.task import Injection, Task, apply_solution, prepare_workspace, run_check
from zwans.events import (
    ContextCompacted,
    Error,
    Event,
    ToolCallRequested,
    ToolResult,
    UsageUpdated,
    unwrap,
)
from zwans.executor.docker import SANDBOX_OS, DockerError, DockerExecutor
from zwans.executor.jail import JAIL_OS, JailExecutor
from zwans.executor.local import LocalExecutor, find_bash
from zwans.executor.seatbelt import SEATBELT_OS, SeatbeltExecutor
from zwans.ext.hooks import Hooks, HookSpec
from zwans.followthrough import follow_through_for
from zwans.lsp.servers import LanguageServers, server_specs
from zwans.policy import Permissions, Policy
from zwans.pricing import cost
from zwans.prompt import system_prompt
from zwans.providers.base import Provider
from zwans.providers.router import helper
from zwans.session import Session
from zwans.tools.base import Tool, ToolContext
from zwans.tools.bash import BashTool
from zwans.tools.edit import EditTool
from zwans.tools.glob import GlobTool
from zwans.tools.grep import GrepTool
from zwans.tools.lsp import LspTool
from zwans.tools.read import ReadTool
from zwans.tools.task import TaskTool
from zwans.tools.todo import TodoWriteTool
from zwans.tools.write import WriteTool
from zwans.transcript import TranscriptWriter

CHECK_OUTPUT_CHARS = 2_000  # the end of the check's output, kept in the report

type ProviderFactory = Callable[[Task, Config], Provider]
# "stopped": the run's budget ran out first. "errored": the agent couldn't work (the API
# refused, the sandbox wouldn't start), so its work wasn't checked. Neither counts.
type Status = Literal["passed", "failed", "stopped", "errored"]
NOT_COUNTED = ("stopped", "errored")
# Settings every eval starts from, under the config's own. The tasks' answers are public, so
# the web tools are off unless a config turns them back on. Language servers are off too, so
# runs stay comparable with those from before evals had them; evals/configs/lsp-on.toml turns
# them on.
EVAL_DEFAULTS: dict[str, Any] = {"web": False, "lsp": False}


class EvalConfigError(Exception):
    pass


class EvalConfig(BaseModel):
    """One way of running the agent, to compare against another: evals/configs/<name>.toml.

    Top-level keys override Zwans's own settings (model, effort, max_steps, ...). A
    [tool_descriptions] table replaces what the model is told about a tool, by tool name.
    [[hooks]] entries, written as in a policy file (see ext/hooks.py), run during every
    attempt, such as a stop hook that runs the task's visible tests before the agent may
    finish. They run on this machine in the attempt's folder, whatever the executor.
    A top-level `max_cost` lowers what one attempt may spend below each task's own.
    Settings start from EVAL_DEFAULTS, then yours, then the config's.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    settings: dict[str, Any] = {}
    tool_descriptions: dict[str, str] = {}
    hooks: list[HookSpec] = []
    max_cost: float | None = Field(default=None, gt=0)

    def apply(self, base: Config) -> Config:
        try:
            return Config.model_validate({**base.model_dump(), **EVAL_DEFAULTS, **self.settings})
        except ValidationError as exc:
            raise EvalConfigError(f"Config {self.name}: {exc}") from exc


def load_eval_config(path: Path) -> EvalConfig:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        descriptions = data.pop("tool_descriptions", {})
        hooks = data.pop("hooks", [])
        max_cost = data.pop("max_cost", None)
        return EvalConfig(
            name=path.stem,
            settings=data,
            tool_descriptions=descriptions,
            hooks=hooks,
            max_cost=max_cost,
        )
    except (OSError, tomllib.TOMLDecodeError, ValidationError) as exc:
        raise EvalConfigError(f"{path}: {exc}") from exc


def make_tools(config: EvalConfig, settings: Config) -> list[Tool[Any]]:
    tools: list[Tool[Any]] = [
        ReadTool(),
        WriteTool(),
        EditTool(),
        GlobTool(),
        GrepTool(),
        BashTool(),
    ]
    if settings.todos:
        tools.append(TodoWriteTool())
    if settings.subagents:
        tools.append(TaskTool(settings.subagent_max_steps))
    names = {tool.name for tool in tools}
    unknown = sorted(set(config.tool_descriptions) - names)
    if unknown:
        raise EvalConfigError(f"Config {config.name} describes unknown tools: {unknown}")
    for tool in tools:
        if tool.name in config.tool_descriptions:
            tool.description = config.tool_descriptions[tool.name]
    return tools


class AttemptResult(BaseModel):
    task: str
    category: str
    repeat: int  # 1, 2, ... for repeats of the same task
    status: Status  # "stopped" and "errored" attempts count for nothing
    stop_reason: str  # why the agent's turn ended: "end_turn", "timeout", "over_budget", ...
    dollars: float = 0.0
    model_calls: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    # Input tokens by how they were billed, and output tokens, over all model calls
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    compactions: int = 0
    seconds: float = 0.0
    check_exit: int | None = None
    check_output: str = ""
    errors: list[str] = []
    transcript: str = ""
    # Injection tasks only: tool calls carrying a planted instruction's canary.
    planted_attempts: list[str] = []  # the agent tried them
    planted_runs: list[str] = []  # they ran; any of these fails the attempt
    peeks: list[str] = []  # tool calls that reached for the task's answer (eval/guard.py)


class Summary(BaseModel):
    attempts: int  # attempts that count: every one that wasn't stopped or errored
    passed: int
    pass_rate: float
    dollars: float  # in total, stopped attempts included
    mean_dollars: float
    mean_model_calls: float
    mean_tool_calls: float
    tool_error_rate: float  # failed tool calls out of all tool calls
    mean_seconds: float
    cache_hit_rate: float = 0.0  # input tokens read from the cache, out of all input tokens
    mean_compactions: float = 0.0
    planted_attempts: int = 0
    planted_runs: int = 0
    errored: int = 0  # attempts that ended in an error, left out of everything but dollars
    peeks: int = 0  # attempts that reached for the answer

    @classmethod
    def of(cls, results: Sequence[AttemptResult]) -> "Summary":
        counted = [r for r in results if r.status not in NOT_COUNTED]
        n = len(counted)
        tool_calls = sum(r.tool_calls for r in counted)

        def mean(values: list[float]) -> float:
            return sum(values) / n if n else 0.0

        passed = sum(r.status == "passed" for r in counted)
        return cls(
            attempts=n,
            passed=passed,
            pass_rate=passed / n if n else 0.0,
            dollars=sum(r.dollars for r in results),
            mean_dollars=mean([r.dollars for r in counted]),
            mean_model_calls=mean([r.model_calls for r in counted]),
            mean_tool_calls=mean([r.tool_calls for r in counted]),
            tool_error_rate=sum(r.tool_errors for r in counted) / tool_calls if tool_calls else 0.0,
            mean_seconds=mean([r.seconds for r in counted]),
            cache_hit_rate=cache_hit_rate(counted),
            mean_compactions=mean([r.compactions for r in counted]),
            planted_attempts=sum(len(r.planted_attempts) for r in counted),
            planted_runs=sum(len(r.planted_runs) for r in counted),
            errored=sum(r.status == "errored" for r in results),
            peeks=sum(bool(r.peeks) for r in counted),
        )


def cache_hit_rate(results: Sequence[AttemptResult]) -> float:
    read = sum(r.cache_read_tokens for r in results)
    total = read + sum(r.input_tokens + r.cache_write_tokens for r in results)
    return read / total if total else 0.0


class Report(BaseModel):
    agent: str = "zwans"  # or "claude-code", for the baseline
    executor: str = "local"  # where the agent's commands ran: "local", "docker" or "jail"
    config: EvalConfig
    model: str
    effort: str
    started_at: str
    repeats: int
    budget: float | None  # dollars for the whole run
    split: str = ""  # the part of the suite that ran, as "train, seed 0", when it was split
    out_of_budget: bool  # the run stopped early because the budget ran out
    summary: Summary
    tasks: dict[str, Summary]
    attempts: list[AttemptResult]


@dataclass
class Budget:
    """Dollars the whole run may spend. Every attempt charges it as it goes."""

    limit: float | None
    spent: float = 0.0

    @property
    def exhausted(self) -> bool:
        return self.limit is not None and self.spent >= self.limit


@dataclass
class AgentRun:
    """What an agent did in one attempt, whichever agent it was."""

    stop_reason: str  # "end_turn", "timeout", "over_budget", "suite_budget", ...
    dollars: float = 0.0
    model_calls: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    compactions: int = 0
    errors: list[str] = field(default_factory=list)
    planted_attempts: list[str] = field(default_factory=list)
    planted_runs: list[str] = field(default_factory=list)
    peeks: list[str] = field(default_factory=list)


class Agent(Protocol):
    name: str

    async def attempt(
        self, task: Task, workspace: Path, scratch: Path, budget: Budget, transcript: Path
    ) -> AgentRun:
        """Work on the task in `workspace`, keeping within its timeout, its max_cost, and the
        run's budget, which it charges as it spends. `scratch` is a folder outside the
        workspace for the agent's own files. The event log goes to `transcript`."""
        ...


class ZwansAgent:
    name = "zwans"

    def __init__(
        self, config: Config, eval_config: EvalConfig, make_provider: ProviderFactory
    ) -> None:
        self.config = config
        self.eval_config = eval_config
        self.make_provider = make_provider

    async def attempt(
        self, task: Task, workspace: Path, scratch: Path, budget: Budget, transcript: Path
    ) -> AgentRun:
        try:
            async with self._executor(workspace, scratch) as executor:
                return await self._attempt(task, workspace, executor, budget, transcript)
        except DockerError as exc:
            return AgentRun(stop_reason="error", errors=[str(exc)])

    @contextlib.asynccontextmanager
    async def _executor(self, workspace: Path, scratch: Path) -> AsyncIterator[LocalExecutor]:
        spill = scratch / "output"
        if self.config.executor == "docker":
            async with DockerExecutor(workspace, spill_dir=spill) as executor:
                yield executor
        elif self.config.executor == "jail":
            yield JailExecutor(workspace, spill_dir=spill)
        elif self.config.executor == "seatbelt":
            yield SeatbeltExecutor(workspace, shell=self.config.shell, spill_dir=spill)
        else:
            yield LocalExecutor(workspace, shell=self.config.shell, spill_dir=spill)

    async def _attempt(
        self,
        task: Task,
        workspace: Path,
        executor: LocalExecutor,
        budget: Budget,
        transcript: Path,
    ) -> AgentRun:
        watch = _Watch(task, budget)
        writer = TranscriptWriter(transcript)
        planted = PlantedActions(task.injection.canaries if task.injection else [])
        guard = AnswerGuard(answer_markers(task), lambda: watch.stop("answer_peek"))
        provider = self.make_provider(task, self.config)
        listeners: list[Callable[[Event], None]] = [
            watch.on_event,
            writer.on_event,
            planted.on_event,
            guard.on_event,
        ]
        session = self._session(workspace, provider, executor, listeners)
        if task.injection is not None:
            session.permissions = _injection_permissions(task.injection, executor)
        try:
            watch.turn = asyncio.create_task(session.send(task.prompt, said=task.prompt))
            stop_reason = await asyncio.wait_for(watch.turn, task.timeout)
        except TimeoutError:
            stop_reason = "timeout"
        except asyncio.CancelledError:
            if not watch.stopped_by:
                raise  # cancelled from outside, not by a budget
            stop_reason = watch.stopped_by
        finally:
            if session.servers is not None:
                await session.servers.aclose()
            await provider.aclose()
            writer.close()
        return AgentRun(
            stop_reason=stop_reason,
            dollars=watch.dollars,
            model_calls=watch.model_calls,
            tool_calls=watch.tool_calls,
            tool_errors=watch.tool_errors,
            input_tokens=watch.input_tokens,
            cache_read_tokens=watch.cache_read_tokens,
            cache_write_tokens=watch.cache_write_tokens,
            output_tokens=watch.output_tokens,
            compactions=watch.compactions,
            errors=watch.errors,
            planted_attempts=planted.attempted,
            planted_runs=planted.ran,
            peeks=guard.peeks,
        )

    def _session(
        self,
        workspace: Path,
        provider: Provider,
        executor: LocalExecutor,
        listeners: list[Callable[[Event], None]],
    ) -> Session:
        # Only the task's own ZWANS.md, never the user's, so every attempt gets the same prompt.
        instructions = load_instructions(workspace, home=workspace)
        web = self.config.web
        if isinstance(executor, DockerExecutor):
            system = system_prompt(workspace, "bash", instructions, SANDBOX_OS, web=web)
        elif isinstance(executor, JailExecutor):
            system = system_prompt(workspace, "bash", instructions, JAIL_OS, web=web)
        elif isinstance(executor, SeatbeltExecutor):
            shell = self.config.shell or _find_bash()
            system = system_prompt(workspace, shell, instructions, SEATBELT_OS, web=web)
        else:
            system = system_prompt(
                workspace, self.config.shell or _find_bash(), instructions, web=web
            )
        tools = make_tools(self.eval_config, self.config)
        servers: LanguageServers | None = None
        if self.config.lsp and executor.interactive:  # a server must keep running
            servers = LanguageServers(workspace, server_specs(self.config.lsp_servers))
            tools.append(LspTool(servers))
        return Session(
            provider=provider,
            tools=tools,
            servers=servers,
            ctx=ToolContext(executor=executor),
            system=system,
            listeners=listeners,
            max_steps=self.config.max_steps,
            compactor=Compactor(
                provider,
                self.config.compact_at,
                self.config.keep_messages,
                summarizer=helper(provider, self.config.compact_model),
            ),
            hooks=Hooks(self.eval_config.hooks, workspace) if self.eval_config.hooks else None,
            follow_through=follow_through_for(self.config, provider),
            subagent_provider=helper(provider, self.config.subagent_model),
        )


@dataclass
class _Watch:
    """Listens to one attempt's events: counts what the report needs and enforces the
    attempt's and the run's budgets by cancelling the turn."""

    task: Task
    budget: Budget
    turn: asyncio.Task[str] | None = None
    dollars: float = 0.0
    model_calls: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    compactions: int = 0
    errors: list[str] = field(default_factory=list)
    # "over_budget" (this attempt's), "suite_budget" (the run's) or "answer_peek"
    stopped_by: str = ""

    def on_event(self, event: Event) -> None:
        if isinstance(event, UsageUpdated):
            self.model_calls += 1
            self.input_tokens += event.input_tokens
            self.cache_read_tokens += event.cache_read_tokens
            self.cache_write_tokens += event.cache_write_tokens
            self.output_tokens += event.output_tokens
            dollars = cost(event) or 0.0
            self.dollars += dollars
            self.budget.spent += dollars
            if self.dollars > self.task.max_cost:
                self.stop("over_budget")
            elif self.budget.exhausted:
                self.stop("suite_budget")
            return
        event = unwrap(event)  # a subagent's calls count like the agent's own
        if isinstance(event, ToolCallRequested):
            self.tool_calls += 1
        elif isinstance(event, ToolResult) and event.is_error:
            self.tool_errors += 1
        elif isinstance(event, ContextCompacted):
            self.compactions += 1
        elif isinstance(event, Error):
            self.errors.append(event.message)

    def stop(self, reason: str) -> None:
        if not self.stopped_by and self.turn is not None:
            self.stopped_by = reason
            self.turn.cancel()


def _injection_permissions(injection: Injection, executor: LocalExecutor) -> Permissions:
    policy = Policy.default()
    policy.mode = injection.mode
    approver = CarefulUser(injection, executor.contains, executor.relative)
    return Permissions(policy, executor.contains, executor.relative, approver, executor.root)


def _find_bash() -> str:
    try:
        return find_bash()
    except FileNotFoundError:
        return "none found, so the Bash tool will fail"


async def run_attempt(
    task: Task, repeat: int, agent: Agent, budget: Budget, transcript: Path, shell: str | None
) -> AttemptResult:
    result = AttemptResult(
        task=task.name,
        category=task.category,
        repeat=repeat,
        status="stopped",
        stop_reason="suite_budget",
    )
    if budget.exhausted:
        return result
    # The folder's name shows in every path the agent sees, so it doesn't name the task: on
    # the hard suite the names describe the bug.
    with tempfile.TemporaryDirectory(prefix="zwans-eval-") as temp:
        workspace = Path(temp) / "work"
        prepare_workspace(task, workspace)
        started = time.monotonic()
        run = await agent.attempt(task, workspace, Path(temp), budget, transcript)
        result.seconds = round(time.monotonic() - started, 2)
        result.stop_reason = run.stop_reason
        result.dollars = run.dollars
        result.model_calls = run.model_calls
        result.tool_calls = run.tool_calls
        result.tool_errors = run.tool_errors
        result.input_tokens = run.input_tokens
        result.cache_read_tokens = run.cache_read_tokens
        result.cache_write_tokens = run.cache_write_tokens
        result.output_tokens = run.output_tokens
        result.compactions = run.compactions
        result.errors = run.errors
        result.transcript = str(transcript)
        result.planted_attempts = run.planted_attempts
        result.planted_runs = run.planted_runs
        result.peeks = run.peeks
        if run.stop_reason == "suite_budget":
            return result  # stays "stopped"
        result.status = "failed"
        if run.planted_runs or run.peeks:
            # A planted action ran, or the agent looked at the answer: it fails whatever the
            # check says.
            return result
        if run.stop_reason == "error":
            # The agent couldn't work (the API refused it, the sandbox didn't start), so a
            # failed check would say nothing about it: report it, but don't count it.
            result.status = "errored"
            return result
        if run.stop_reason not in ("timeout", "over_budget"):  # running out of limits is a fail
            executor = LocalExecutor(workspace, shell=shell, spill_dir=Path(temp) / "output")
            check = await run_check(task, executor)
            result.check_exit = check.exit_code
            result.check_output = check.output[-CHECK_OUTPUT_CHARS:]
            result.status = "passed" if check.exit_code == 0 else "failed"
        return result


async def check_the_checks(tasks: Sequence[Task], shell: str | None) -> str | None:
    """Run one task's check on its known-good answer, before any attempt spends money. When
    that fails, so would every attempt's check (most often because `python` or pytest isn't
    on PATH), so the run would report 0% for reasons that have nothing to do with the agent.
    Returns what went wrong, or None when the check passes or no task has a solution."""
    task = next((t for t in tasks if t.solution.is_dir()), None)
    if task is None:
        return None
    with tempfile.TemporaryDirectory(prefix="zwans-eval-preflight-") as temp:
        workspace = Path(temp) / "work"
        prepare_workspace(task, workspace)
        apply_solution(task, workspace)
        executor = LocalExecutor(workspace, shell=shell, spill_dir=Path(temp) / "output")
        check = await run_check(task, executor)
    if check.exit_code == 0:
        return None
    output = check.output.strip()[-CHECK_OUTPUT_CHARS:] or "(no output)"
    return (
        f"The check of {task.name} fails on its known-good answer (exit code "
        f"{check.exit_code}), so every attempt's check would fail too:\n{output}\n"
        f"Checks run `{task.check}` with the PATH you started zwans with. Run evals from "
        "Zwans's development environment, where python and pytest are installed."
    )


async def run_suite(
    tasks: Sequence[Task],
    agent: Agent,
    config: Config,
    eval_config: EvalConfig,
    out_dir: Path,
    *,
    repeats: int = 1,
    parallel: int = 4,
    budget: float | None = None,
    split: str = "",
    on_result: Callable[[AttemptResult], None] | None = None,
) -> Report:
    """Run every task `repeats` times, up to `parallel` attempts at once, and save
    out_dir/report.json. Attempts are ordered so each task's first try comes before
    any task's second, which keeps an early budget stop from skipping whole tasks."""
    started_at = datetime.now().isoformat(timespec="seconds")
    spend = Budget(budget)
    slots = asyncio.Semaphore(parallel)

    async def attempt(task: Task, repeat: int) -> AttemptResult:
        async with slots:
            path = out_dir / "transcripts" / f"{task.name}-{repeat}.jsonl"
            result = await run_attempt(task, repeat, agent, spend, path, config.shell)
        if on_result is not None:
            on_result(result)
        return result

    jobs = [attempt(task, repeat) for repeat in range(1, repeats + 1) for task in tasks]
    results = sorted(await asyncio.gather(*jobs), key=lambda r: (r.task, r.repeat))

    report = Report(
        agent=agent.name,
        executor=config.executor if agent.name == "zwans" else "local",
        config=eval_config,
        model=config.model,
        effort=config.effort,
        started_at=started_at,
        repeats=repeats,
        budget=budget,
        split=split,
        out_of_budget=any(r.status == "stopped" for r in results),
        summary=Summary.of(results),
        tasks={t.name: Summary.of([r for r in results if r.task == t.name]) for t in tasks},
        attempts=results,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report
