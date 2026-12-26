"""`zwans race`: one task given to two sides at once, in the terminal, each side a model and
optionally an agent type, each in its own copy of the folder (races.py). A check, when
given, judges both the same way once they finish."""

import asyncio
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from zwans import races
from zwans.checkpoints import CheckpointError
from zwans.cli.terminal_text import printable
from zwans.config import ConfigError, load_settings
from zwans.events import Event, ToolCallRequested, TurnEnded
from zwans.executor.docker import DockerError
from zwans.executor.shutdown import SessionRunner
from zwans.policy import PolicyError
from zwans.policy.rules import MODES, Mode
from zwans.runtime import OpenedSession, choose_agent, open_session
from zwans.store import SessionError

COLOURS = ["cyan", "magenta"]  # a side's letter, by side
ARG_KEYS = ("path", "command", "pattern", "url", "query", "agent")  # what a call line shows
ARG_CHARS = 70
EXIT_INTERRUPTED = 130


def race(
    task: Annotated[str, typer.Argument(help="The task, as you'd give it to one model.")],
    model: Annotated[
        list[str] | None,
        typer.Option(
            "--model",
            "-m",
            help="A side's model. Give it twice for one each, once for both; left out, both "
            "use the configured model.",
            show_default=False,
        ),
    ] = None,
    agent: Annotated[
        list[str] | None,
        typer.Option(
            "--agent",
            "-a",
            help="The agent type a side works as (see zwans agents), or off for none. Give it "
            "twice for one each, once for both.",
            show_default=False,
        ),
    ] = None,
    check: Annotated[
        str | None,
        typer.Option(
            help="A command run in each side's copy once it finishes, as the project's tests; "
            "exit code 0 passes.",
            show_default=False,
        ),
    ] = None,
    budget: Annotated[
        float | None,
        typer.Option(min=0, help="The most both sides may spend between them, in dollars."),
    ] = None,
    mode: Annotated[
        str | None,
        typer.Option(
            help="read-only, ask or auto. A terminal race can't ask, so ask's questions are "
            "refused; auto lets edits and local commands run.",
            show_default=False,
        ),
    ] = None,
    workspace: Annotated[
        Path,
        typer.Option(
            "--workspace", "-w", exists=True, file_okay=False, help="The folder to race in."
        ),
    ] = Path("."),
    fake_script: Annotated[
        Path | None,
        typer.Option(hidden=True, help="Replay model responses from a JSON file, for tests."),
    ] = None,
) -> None:
    """Race two models, or two agent types, on one task.

    Each side works in its own copy of the folder, so neither touches your files. Keep the
    result you like from the web UI's Races page, where this race is listed too.
    """
    try:
        config, env = load_settings()
    except ConfigError as exc:
        _fail(str(exc))
    chosen: Mode | None = None
    if mode is not None:
        chosen = next((m for m in MODES if m == mode), None)
        if chosen is None:
            _fail(f"{mode!r} isn't a mode: read-only, ask or auto.")
    if not task.strip():
        _fail("Give the sides a task.")
    if budget is not None and not budget > 0:
        _fail("A race's budget is more than $0, or none.")
    try:
        models = races.sides(model or [], config.model)
        agents = races.sides([races.agent_name(name) for name in agent or []], "")
    except races.RaceError as exc:
        _fail(str(exc))

    root = workspace.resolve()
    found = races.Race(
        id=races.new_id(),
        prompt=task.strip(),
        workspace=str(root),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        budget=budget,
        check=(check or "").strip(),
    )
    folder = config.home / races.RACES / found.id
    printer = Printer()
    opened: list[OpenedSession] = []
    try:
        for index, (letter, name, kind) in enumerate(zip(races.LANES, models, agents, strict=True)):
            copy = folder / letter
            races.copy_project(root, copy)
            side = open_session(
                config,
                env,
                workspace=copy,
                model=name,
                mode=chosen,
                listeners=[printer.listener(index)],
                fake_script=fake_script,
            )
            opened.append(side)
            if kind:
                choose_agent(side, kind)  # which may bring its own model
            if side.policy.untrusted is not None:
                typer.secho(
                    printable(
                        f"{side.policy.untrusted} isn't trusted, so the rules that would loosen "
                        "the policy or run hooks are left out. Trust it from the terminal with "
                        "`zwans`."
                    ),
                    fg="yellow",
                    err=True,
                )
            found.lanes.append(
                races.Lane(model=side.model, folder=str(copy), session_id=side.id, agent=kind)
            )
    except (races.RaceError, ConfigError, SessionError, PolicyError, OSError) as exc:
        for side in opened:
            asyncio.run(side.close())
        shutil.rmtree(folder, ignore_errors=True)
        _fail(str(exc))

    races.save(config.home, found)
    if budget is not None:
        races.share_budget(budget, opened)
    printer.banner(found)
    if chosen is None and opened[0].policy.policy.mode == "ask":
        typer.secho(
            "Permission questions are refused in a terminal race; --mode auto lets edits and "
            "local commands run.",
            dim=True,
        )
    raise typer.Exit(_run(found, opened, printer))


def _run(found: races.Race, opened: list[OpenedSession], printer: "Printer") -> int:
    changed: list[int | None] = [None] * len(opened)
    outcome = 1
    with SessionRunner() as runner:
        try:
            runner.run(_race(found, opened, changed))
            outcome = 0
        except KeyboardInterrupt:
            typer.secho("\nStopped.", dim=True)
            outcome = EXIT_INTERRUPTED
        except DockerError as exc:
            typer.secho(str(exc), fg="red", err=True)
            outcome = 2
        finally:
            for side in opened:
                runner.run_cleanup(side.close())
            races.save(opened[0].config.home, found)
    printer.summary(found, opened, changed)
    if outcome:
        return outcome
    if found.check:
        return 0 if any(lane.checked and lane.checked.passed for lane in found.lanes) else 1
    return 0 if all(stop == "end_turn" for stop in printer.stops) else 1


async def _race(found: races.Race, opened: list[OpenedSession], changed: list[int | None]) -> None:
    async def side(index: int) -> None:
        session = opened[index]
        await session.start()
        await session.session.send(found.prompt, said=found.prompt)
        if found.check:
            found.lanes[index].checked = await races.run_check(session.executor, found.check)
        if session.checkpoints is not None and session.checkpoints.available:
            try:
                changes, _ = await session.checkpoints.since_start()
                changed[index] = len(changes)
            except CheckpointError:
                pass

    await asyncio.gather(*(side(index) for index in range(len(opened))))


class Printer:
    """Prints each side's calls and endings as one line each, marked with its letter."""

    def __init__(self) -> None:
        self.stops: list[str] = ["" for _ in races.LANES]

    def listener(self, index: int) -> Callable[[Event], None]:
        def on_event(event: Event) -> None:
            if isinstance(event, ToolCallRequested) and event.by == "model":
                self._line(index, f"{event.name} {_what(event.args)}".rstrip())
            elif isinstance(event, TurnEnded):
                self.stops[index] = event.stop_reason
                detail = f": {event.detail}" if event.detail else ""
                self._line(index, f"{_ending(event.stop_reason)}{detail}")

        return on_event

    def _line(self, index: int, text: str) -> None:
        letter = typer.style(races.LANES[index].upper(), fg=COLOURS[index], bold=True)
        typer.echo(f"{letter}  {printable(text)}")

    def banner(self, found: races.Race) -> None:
        typer.secho(printable(f"Race {found.id}: {found.prompt.splitlines()[0]}"), bold=True)
        for index, lane in enumerate(found.lanes):
            self._line(index, races.label(lane))
        details = [f"check `{found.check}`" if found.check else "no check"]
        details.append(f"${found.budget:.2f} between them" if found.budget else "no budget")
        typer.secho(printable(", ".join(details)), dim=True)

    def summary(
        self, found: races.Race, opened: list[OpenedSession], changed: list[int | None]
    ) -> None:
        typer.echo("")
        for index, (lane, side) in enumerate(zip(found.lanes, opened, strict=True)):
            parts = [
                races.label(lane),
                _ending(self.stops[index]) if self.stops[index] else "didn't finish",
                _count(side.session.turn, "turn"),
                f"${side.meter.session_dollars:.4f}",
            ]
            if changed[index] is not None:
                parts.append(f"{_count(changed[index] or 0, 'file')} changed")
            if lane.checked is not None:
                if lane.checked.passed:
                    parts.append("check passed")
                elif lane.checked.exit_code is None:
                    parts.append("check timed out")
                else:
                    parts.append(f"check failed (exit {lane.checked.exit_code})")
            self._line(index, " | ".join(parts))
        total = sum(side.meter.session_dollars for side in opened)
        typer.secho(f"Both cost ${total:.4f}.", dim=True)
        copies = Path(found.lanes[0].folder).parent
        typer.secho(
            printable(
                f"The copies are in {copies}. Keep one from the web UI's Races page (zwans serve)."
            ),
            dim=True,
        )


def _what(args: dict[str, object]) -> str:
    key = next((k for k in ARG_KEYS if isinstance(args.get(k), str)), None)
    if key is None:
        return ""
    lines = str(args[key]).strip().splitlines() or [""]
    first = lines[0]
    return first if len(first) <= ARG_CHARS else first[: ARG_CHARS - 1] + "…"


def _ending(stop_reason: str) -> str:
    return "finished" if stop_reason == "end_turn" else f"stopped ({stop_reason})"


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _fail(message: str) -> NoReturn:
    typer.secho(printable(message), fg="red", err=True)
    raise typer.Exit(2)
