"""`zwans schedule`: tasks Zwans does on a cron schedule, unattended (schedules.py)."""

import asyncio
import contextlib
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal, cast

import typer

from zwans.cli.terminal_text import printable
from zwans.config import ConfigError, load_settings
from zwans.schedules import (
    DEFAULT_BUDGET,
    LABEL,
    LOGS,
    Scheduled,
    ScheduleError,
    add,
    crontab_line,
    get,
    launch_agent,
    load,
    outcome,
    remove,
    run_now,
    start_detached,
    tick,
    upcoming,
)
from zwans.tools.cron import explain, parse

schedule_app = typer.Typer(
    no_args_is_help=True,
    help="Tasks Zwans does on a schedule, with nobody watching: add, list, remove, run.",
)

ZWANS = [sys.executable, "-m", "zwans"]


def _home() -> tuple[Path, dict[str, str]]:
    try:
        config, env = load_settings()
    except ConfigError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    return config.home, env


def _fail(exc: Exception) -> typer.Exit:
    typer.secho(printable(str(exc)), fg="red", err=True)
    return typer.Exit(2)


@schedule_app.command("add")
def add_command(
    cron: Annotated[str, typer.Argument(help='When, as cron: "0 9 * * 1-5" is 9:00 on weekdays.')],
    task: Annotated[str, typer.Argument(help="What to do, as you'd type it to Zwans.")],
    workspace: Annotated[
        Path, typer.Option("--workspace", "-w", help="The folder to work in.")
    ] = Path("."),
    name: Annotated[
        str, typer.Option("--name", "-n", help="Its name; from the task if left out.")
    ] = "",
    mode: Annotated[
        str,
        typer.Option(
            help="ask (default): reads, and changes only what rules allow. auto: edits files "
            "and runs local commands too. read-only: reads only. Whatever would ask is refused."
        ),
    ] = "ask",
    model: Annotated[str | None, typer.Option(help="The model; the config's if left out.")] = None,
    budget: Annotated[
        float, typer.Option(help="Dollars a run may spend at most.")
    ] = DEFAULT_BUDGET,
) -> None:
    """Do a task on a schedule. Its runs are saved sessions, and each ends with a notification."""
    home, _ = _home()
    if mode not in ("read-only", "ask", "auto"):
        raise _fail(ScheduleError("The mode is read-only, ask or auto."))
    chosen = cast(Literal["read-only", "ask", "auto"], mode)
    try:
        item = add(
            home, name or _name_from(task, home), cron, task, workspace, chosen, model, budget
        )
    except ScheduleError as exc:
        raise _fail(exc) from exc
    how = f"{item.mode}, ${item.budget:g} a run"
    typer.echo(printable(f"Added {item.name}: {_when(item)}, in {item.workspace} ({how})."))
    for run in upcoming(item, datetime.now(UTC)):
        typer.secho(f"  next: {run:%a %Y-%m-%d %H:%M}", dim=True)
    if item.mode == "auto":
        typer.secho(
            "auto: it will edit files and run commands in that folder with nobody watching. "
            "Network commands still ask, so they're refused.",
            fg="yellow",
        )
    _ensure_background(home)


@schedule_app.command("list")
def list_command() -> None:
    """The schedules, with when each runs next and how its last run went."""
    home, _ = _home()
    try:
        schedules = load(home)
    except ScheduleError as exc:
        raise _fail(exc) from exc
    if not schedules:
        typer.echo('No schedules. Add one: zwans schedule add "0 9 * * 1-5" "Run the tests" -w .')
        return
    now = datetime.now(UTC)
    for item in schedules:
        typer.echo(f"{typer.style(item.name, bold=True)}: {_when(item)}")
        typer.echo(printable(f"  {item.task}"))
        nxt = upcoming(item, now, 1)
        details = [item.workspace, item.mode, f"${item.budget:g} a run"]
        if item.model:
            details.append(item.model)
        typer.secho(printable("  " + " · ".join(details)), dim=True)
        last = f"last {item.last_run.astimezone():%a %H:%M}" if item.last_run else "not run yet"
        typer.secho(f"  next {nxt[0]:%a %Y-%m-%d %H:%M} · {last}" if nxt else f"  {last}", dim=True)
        logs = sorted((home / LOGS / item.name).glob("*.log"))
        if logs:
            typer.secho(f"  log: {logs[-1]}", dim=True)


@schedule_app.command("remove")
def remove_command(name: Annotated[str, typer.Argument(help="The schedule's name.")]) -> None:
    """Stop doing a task on its schedule. Its logs and sessions stay."""
    home, _ = _home()
    try:
        left = remove(home, name)
    except ScheduleError as exc:
        raise _fail(exc) from exc
    typer.echo(f"Removed {name}.")
    if not left:
        _stop_background(home)


@schedule_app.command("run")
def run_command(
    name: Annotated[str, typer.Argument(help="The schedule's name.")],
    log: Annotated[Path | None, typer.Option(hidden=True)] = None,
) -> None:
    """Run a schedule's task now, as it runs on its schedule: unattended, in its mode."""
    home, _ = _home()
    try:
        item = get(home, name)
    except ScheduleError as exc:
        raise _fail(exc) from exc
    path = log or home / LOGS / item.name / f"{datetime.now():%Y%m%d-%H%M%S}.log"
    if log is None:
        typer.secho(f"Running {item.name} unattended; its output goes to {path}", dim=True)
    code, session = run_now(home, item, ZWANS, path, {**os.environ})
    message = outcome(item, code, session)
    typer.echo(printable(message))
    asyncio.run(_notify(f"Zwans: {item.name}", message))
    raise typer.Exit(code)


@schedule_app.command("tick", hidden=True)
def tick_command() -> None:
    """Start whatever has come due. The background job runs it once a minute."""
    home, _ = _home()
    try:
        notes = tick(home, datetime.now(UTC), lambda item: start_detached(home, item, ZWANS))
    except ScheduleError as exc:
        raise _fail(exc) from exc
    for note in notes:
        typer.echo(f"{datetime.now():%Y-%m-%d %H:%M} {note}")


# -- helpers


def _name_from(task: str, home: Path) -> str:
    words = "".join(c if c.isalnum() else " " for c in task.lower()).split()[:4]
    base = "-".join(words)[:30].strip("-") or "task"
    taken = {s.name for s in load(home)}
    name, number = base, 2
    while name in taken:
        name, number = f"{base}-{number}", number + 1
    return name


def _when(item: Scheduled) -> str:
    schedule, _ = parse(item.cron)
    return f"{explain(schedule)} ({item.cron})"


async def _notify(title: str, message: str) -> None:
    from zwans.tools.base import ToolError
    from zwans.tools.notify import available, notify

    if not available():
        return
    with contextlib.suppress(ToolError):  # the log and the saved session still say how it went
        await notify(title[:60], message[:200])


def _agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _ensure_background(home: Path) -> None:
    """Make sure something ticks once a minute: a launchd agent on macOS. Elsewhere, say
    what to add to crontab, which isn't changed for you."""
    if sys.platform != "darwin":
        typer.echo("To run schedules, add this line to your crontab (crontab -e):")
        typer.echo(f"  {crontab_line(ZWANS, home)}")
        return
    (home / LOGS).mkdir(parents=True, exist_ok=True)
    extra = {k: os.environ[k] for k in ("ZWANS_HOME", "ZWANS_CONFIG") if os.environ.get(k)}
    plist = launch_agent(ZWANS, home, os.environ.get("PATH", "/usr/bin:/bin"), extra)
    path = _agent_path()
    if path.exists() and path.read_bytes() == plist and _loaded():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plist)
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    ran = _launchctl("bootstrap", f"gui/{os.getuid()}", str(path))
    if ran.returncode != 0:
        typer.secho(
            f"The background job didn't start: {ran.stderr.strip() or ran.returncode}. "
            f"Try: launchctl bootstrap gui/$(id -u) {path}",
            fg="red",
        )
        return
    typer.secho(f"A background job checks the schedules once a minute ({path}).", dim=True)


def _stop_background(home: Path) -> None:
    if sys.platform != "darwin":
        typer.echo("No schedules are left; the crontab line for zwans schedule tick can go.")
        return
    path = _agent_path()
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    path.unlink(missing_ok=True)
    typer.secho("No schedules are left, so the background job is stopped and removed.", dim=True)


def _loaded() -> bool:
    if sys.platform != "darwin":  # launchd's job: only macOS has one
        return False
    return _launchctl("print", f"gui/{os.getuid()}/{LABEL}").returncode == 0


def _launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True, check=False)
