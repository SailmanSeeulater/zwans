"""`zwans pr follow`: after a pull request is opened, fix what CI and reviewers find until
it's green, merged or closed (following.py)."""

import asyncio
import contextlib
from pathlib import Path
from typing import Annotated, cast

import httpx
import typer

from zwans.cli.approval import ask_waiting, can_prompt, load_with_trust, terminal_approver
from zwans.cli.render import Renderer
from zwans.cli.serve import read_server_file
from zwans.cli.terminal_text import printable
from zwans.config import Config, ConfigError, load_settings
from zwans.executor.docker import DockerError
from zwans.executor.shutdown import SessionRunner
from zwans.following import (
    DEFAULT_BUDGET,
    DEFAULT_EVERY,
    DEFAULT_ROUNDS,
    LEAST_EVERY,
    MOST_ROUNDS,
    Ended,
    Follower,
    FollowSpec,
    consent,
    load,
)
from zwans.policy import PolicyError
from zwans.policy.engine import Approval
from zwans.policy.rules import MODES
from zwans.pull_branch import FollowError
from zwans.pulls import Pull, PullError, View, count
from zwans.runtime import OpenedSession, open_session
from zwans.store import SessionError, SessionStore
from zwans.waiting import EXIT_WAITING, Waiting

pr_app = typer.Typer(no_args_is_help=True, help="Follow a pull request once it's open.")

EXIT_INTERRUPTED = 130


@pr_app.callback()
def pull_requests() -> None:
    """Follow a pull request once it's open."""


@pr_app.command("follow")
def follow_command(
    number: Annotated[
        int | None,
        typer.Argument(help="Its number; the current branch's when left out.", show_default=False),
    ] = None,
    rounds: Annotated[
        int, typer.Option(min=1, max=MOST_ROUNDS, help="The most rounds of fixes.")
    ] = DEFAULT_ROUNDS,
    budget: Annotated[
        float, typer.Option(help="Dollars it may spend at most, over all rounds.")
    ] = DEFAULT_BUDGET,
    every: Annotated[
        float,
        typer.Option(
            min=LEAST_EVERY,
            help="Seconds between looks at GitHub; further apart while nothing changes.",
        ),
    ] = DEFAULT_EVERY,
    check: Annotated[
        str,
        typer.Option(
            help="A command that must pass before each push; the project's tests if left out.",
            show_default=False,
        ),
    ] = "",
    workspace: Annotated[
        Path,
        typer.Option(
            "--workspace",
            "-w",
            exists=True,
            file_okay=False,
            help="Where it's checked out.",
        ),
    ] = Path("."),
    model: Annotated[
        str | None, typer.Option(help="Model to use instead of the configured one.")
    ] = None,
    mode: Annotated[
        str | None,
        typer.Option(
            help="ask or auto, as for any session. With auto, edits and local commands don't ask.",
            show_default=False,
        ),
    ] = None,
    fake_script: Annotated[
        Path | None,
        typer.Option(hidden=True, help="Replay model responses from a JSON file, for tests."),
    ] = None,
) -> None:
    """Fix what CI and reviewers find on a pull request, until it's green with nothing left to
    answer, merged or closed.

    Starting it lets Zwans commit and push its fixes to the pull request's branch, once the
    project's tests pass. It never merges, replies, or pushes anywhere else, and the
    permission mode and rules still decide what it may do. Ctrl+C stops it.
    """
    chosen = next((m for m in MODES if m == mode), None)
    if mode is not None and chosen is None:
        raise _fail(f"{mode!r} isn't a mode: ask or auto.")
    spec = FollowSpec(rounds, budget, every, check)
    if problem := spec.problem():
        raise _fail(problem)
    root = workspace.resolve()
    try:
        config, env = load_settings()
        pull, view = asyncio.run(Pull.find(root, number))
    except (ConfigError, PullError) as exc:
        raise _fail(str(exc)) from exc
    session = _session(config, pull, root)
    if session and (url := _open_in_server(config, session, pull, spec)):
        typer.echo(
            f"The session that shipped it is open in the web UI, so it's followed there: {url}"
        )
        return
    try:
        opened = open_session(
            config,
            env,
            workspace=root,
            resume=session or None,
            model=model,
            mode=chosen,
            approver=terminal_approver if can_prompt() else None,
            listeners=[Renderer(spinner=True).on_event],
            policy_loader=load_with_trust,
            fake_script=fake_script,
        )
    except (ConfigError, SessionError, PolicyError) as exc:
        raise _fail(str(exc)) from exc
    raise typer.Exit(_follow(opened, pull, view, spec))


def _follow(opened: OpenedSession, pull: Pull, view: View, spec: FollowSpec) -> int:
    there = can_prompt()
    follower = Follower(
        opened, pull, view, spec, unattended=not there, answer=_ask if there else None
    )
    with SessionRunner() as runner:
        try:
            try:
                _, problems = runner.run(opened.start())
                runner.run(follower.begin())
            except (DockerError, FollowError) as exc:
                typer.secho(printable(str(exc)), fg="red", err=True)
                return 2
            for problem in problems:
                typer.secho(printable(f"MCP server skipped: {problem}"), fg="yellow", err=True)
            _say_whats_allowed(opened, follower)
            try:
                ended = runner.run(follower.run())
            except KeyboardInterrupt:
                _report(follower.ended)
                return EXIT_INTERRUPTED
            _report(ended)
            told = (
                f"{ended.detail} zwans pr follow {pull.number}" if _waits(ended) else ended.detail
            )
            runner.run(_notify(f"Zwans: PR #{pull.number}", told))
            return EXIT_WAITING if _waits(ended) else 0 if ended.good else 1
        finally:
            runner.run_cleanup(opened.close())
            if not opened.empty:
                typer.secho(f"\nIts session: zwans --resume {opened.id}", dim=True)


def _say_whats_allowed(opened: OpenedSession, follower: Follower) -> None:
    pull, spec = follower.pull, follower.spec
    typer.echo(printable(f"Following {pull.url}: {follower.view.title}"))
    typer.secho(printable(consent(follower.view.branch, follower.checks)), fg="yellow")
    where = f"in session {opened.id}, " if opened.resumed else ""
    limits = f"{count(spec.rounds, 'round')} and ${spec.budget:g} at most"
    mode = opened.policy.policy.mode
    typer.secho(f"{opened.model}, {where}mode {mode}, {limits}. Ctrl+C stops it.", dim=True)


def _report(ended: Ended | None) -> None:
    if ended is None:
        return
    typer.echo(f"\n{printable(ended.summary)}")
    if _waits(ended):
        typer.secho("Follow it again from a terminal to answer, and it goes on.", fg="yellow")


def _waits(ended: Ended) -> bool:
    return ended.reason == "waiting"


async def _ask(waiting: Waiting) -> Approval | None:
    """A question kept from a run with nobody there, asked now that someone is."""
    typer.secho(f"\nIt stopped on {waiting.asked()} to ask you:", dim=True)
    return ask_waiting(waiting)


def _session(config: Config, pull: Pull, root: Path) -> str:
    """The session that shipped the pull request, if it's still here and worked in `root`."""
    record = load(config.home, pull.slug)
    if record is None or not record.session:
        return ""
    store = SessionStore(config.home / "sessions.db")
    try:
        info = store.get(record.session)
    except SessionError:
        return ""
    finally:
        store.close()
    return info.id if Path(info.workspace) == root else ""


def _open_in_server(config: Config, session: str, pull: Pull, spec: FollowSpec) -> str:
    """A session open in `zwans serve` is the server's to run, so it's asked to follow there.
    Returns the server's address, or "" when the session isn't open in one."""
    server = read_server_file(config.home)
    if server is None:
        return ""
    url, headers = str(server["url"]), {"Authorization": f"Bearer {server['token']}"}
    body = {
        "number": pull.number,
        "rounds": spec.rounds,
        "budget": spec.budget,
        "every": spec.every,
        "check": spec.check,
    }
    try:
        with httpx.Client(base_url=url, headers=headers, timeout=60) as client:
            if client.get(f"/api/sessions/{session}").is_error:
                return ""
            reply = client.post(f"/api/sessions/{session}/follow", json=body)
    except httpx.TransportError:
        return ""  # it isn't running any more
    if reply.is_error:
        with contextlib.suppress(ValueError):
            raise _fail(str(cast(dict[str, object], reply.json()).get("detail")))
        raise _fail(f"The server at {url} answered with HTTP {reply.status_code}.")
    return url


async def _notify(title: str, message: str) -> None:
    from zwans.tools.base import ToolError
    from zwans.tools.notify import available, notify

    if available():
        with contextlib.suppress(ToolError):  # it's all in the terminal and the session too
            await notify(title[:60], message[:200])


def _fail(message: str) -> typer.Exit:
    typer.secho(printable(message), fg="red", err=True)
    return typer.Exit(2)
