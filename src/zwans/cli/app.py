"""The `zwans` command: a chat when run alone, or `zwans run "<task>"` for a single task."""

import asyncio
import io
import os
import sys
from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from prompt_toolkit.input import Input, create_input
from prompt_toolkit.input.typeahead import get_typeahead

from zwans import __version__, machine, races, replay, transcript
from zwans.cli.approval import (
    ask_waiting,
    can_prompt,
    load_unasked,
    load_with_trust,
    terminal_approver,
    terminal_question,
)
from zwans.cli.attach import Attached, AttachError, open_remote
from zwans.cli.commands import COMMANDS, Commands, Quit, Reopen, Send, is_command
from zwans.cli.copies import session_app
from zwans.cli.evals import eval_app
from zwans.cli.input import MENTIONED, Command, Composer, echoing, expand_mentions
from zwans.cli.mcp_check import mcp_app
from zwans.cli.output import JsonRun, Output, run_as_json
from zwans.cli.pr import pr_app
from zwans.cli.race import race
from zwans.cli.render import Renderer
from zwans.cli.room import room
from zwans.cli.schedule import schedule_app
from zwans.cli.serve import read_server_file, serve
from zwans.cli.terminal_text import printable
from zwans.command_runs import command_turn
from zwans.config import Config, ConfigError, load_settings
from zwans.context.compaction import SUMMARY_HEADER
from zwans.custom_commands import CustomCommand
from zwans.events import (
    Event,
    PermissionDenied,
    TextDelta,
    ToolCallRequested,
    ToolResult,
    TurnEnded,
    unwrap,
)
from zwans.executor.docker import DockerError
from zwans.executor.shutdown import SessionRunner
from zwans.ext.agents import BUILTIN as BUILTIN_AGENTS
from zwans.ext.agents import agent_folders, find_agents
from zwans.messages import TextBlock, ToolResultBlock, ToolUseBlock
from zwans.policy import PolicyError
from zwans.policy.engine import Approval, PermissionRequest
from zwans.providers.base import ProviderError
from zwans.providers.catalog import Listing, list_all, measure_local, pick_local
from zwans.providers.local import CHECKED, disk_size, rate
from zwans.runtime import OpenedSession, choose_agent, open_session
from zwans.store import SessionError, SessionStore
from zwans.waiting import EXIT_REFUSED, EXIT_WAITING, AnsweredElsewhere

app = typer.Typer(add_completion=False)
app.add_typer(eval_app, name="eval")
app.add_typer(session_app, name="session")
app.add_typer(schedule_app, name="schedule")
app.add_typer(mcp_app, name="mcp")
app.add_typer(pr_app, name="pr")
app.command()(serve)
app.command()(room)
app.command()(race)

EXIT_INTERRUPTED = 130  # the usual exit code after Ctrl+C
REPLAYED_TURNS = 3  # of a resumed session, shown again in the chat
WORKSPACE_WIDTH = 24  # characters of a session's folder that `zwans sessions` shows

Workspace = Annotated[
    Path,
    typer.Option(
        "--workspace", "-w", exists=True, file_okay=False, help="Folder the agent works in."
    ),
]
# None when not given, so --resume can tell a -w for another folder from the default
SessionWorkspace = Annotated[
    Path | None,
    typer.Option(
        "--workspace",
        "-w",
        exists=True,
        file_okay=False,
        help="Folder the agent works in: this one unless given. A resumed session keeps its own.",
        show_default=False,
    ),
]
Model = Annotated[str | None, typer.Option(help="Model to use instead of the configured one.")]
Resume = Annotated[
    str | None,
    typer.Option(help="Continue a saved session: its id from `zwans sessions`, or its start."),
]
Rewind = Annotated[
    int | None,
    typer.Option(
        min=1,
        help="With --resume, first drop every turn after this one from the conversation. "
        "The files stay as they are; /rewind in a chat puts them back too.",
    ),
]


class ModeName(StrEnum):
    read_only = "read-only"
    ask = "ask"
    auto = "auto"


PermissionMode = Annotated[
    ModeName | None,
    typer.Option(
        "--mode",
        help="read-only: only reading. ask (default): ask before changes. auto: edits and local "
        "commands run, network and unknown commands ask. Overrides the policy files.",
    ),
]
AgentName = Annotated[
    str | None,
    typer.Option(
        "--agent",
        help="Work as this agent type (see zwans agents): its instructions, tools, model and "
        "permissions.",
    ),
]
ScheduleName = Annotated[
    str,
    typer.Option(
        hidden=True,
        help="The schedule this is a run of: what needs approval waits for it.",
    ),
]
FakeScript = Annotated[
    Path | None,
    typer.Option(hidden=True, help="Replay model responses from a JSON file, for demos and tests."),
]


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"zwans {__version__}")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_show_version, is_eager=True, help="Show the version and exit."
        ),
    ] = False,
    workspace: SessionWorkspace = None,
    model: Model = None,
    resume: Resume = None,
    rewind: Rewind = None,
    mode: PermissionMode = None,
    agent: AgentName = None,
    fake_script: FakeScript = None,
) -> None:
    """Zwans: a coding agent built from scratch. With no command, starts a chat."""
    if ctx.invoked_subcommand is None:
        raise typer.Exit(_start(None, workspace, model, resume, rewind, mode, fake_script, agent))


@app.command()
def tui(
    workspace: SessionWorkspace = None,
    model: Model = None,
    resume: Resume = None,
    rewind: Rewind = None,
    mode: PermissionMode = None,
    agent: AgentName = None,
    demo: Annotated[
        bool, typer.Option("--demo", help="Watch a scripted session, with no key and no cost.")
    ] = False,
    fake_script: FakeScript = None,
) -> None:
    """Chat in a full-screen interface. `interface = "full"` in the config makes it what plain
    `zwans` opens."""
    if demo and not can_prompt():
        typer.secho("The demo needs a terminal.", fg="red", err=True)
        raise typer.Exit(2)
    raise typer.Exit(
        _start(
            None, workspace, model, resume, rewind, mode, fake_script, agent, full=True, demo=demo
        )
    )


@app.command()
def run(
    task: Annotated[str, typer.Argument(help="What the agent should do.")],
    workspace: SessionWorkspace = None,
    model: Model = None,
    resume: Resume = None,
    rewind: Rewind = None,
    mode: PermissionMode = None,
    agent: AgentName = None,
    fake_script: FakeScript = None,
    schedule: ScheduleName = "",
    output: Annotated[
        Output,
        typer.Option(
            "--output",
            "-o",
            help="text, json (one result object at the end), or events (each event as a line "
            "of JSON, then the result). With the last two, nobody is asked anything.",
        ),
    ] = Output.TEXT,
) -> None:
    """Do one task, then exit. The exit code is 0 when the model finished normally, and 4 when
    it did but calls were refused because nobody was there to approve them."""

    def start(report: JsonRun | None = None) -> int:
        return _start(
            task,
            workspace,
            model,
            resume,
            rewind,
            mode,
            fake_script,
            agent,
            schedule,
            report=report,
        )

    raise typer.Exit(start() if output is Output.TEXT else run_as_json(output, start))


@app.command("carry-on", hidden=True)
def carry_on(
    session: Annotated[str, typer.Argument(help="The session that's waiting.")],
    call_id: Annotated[str, typer.Argument(help="The call it waits for an answer to.")],
    answer: Annotated[Approval, typer.Argument(help="once, always or no.")],
    model: Model = None,
    fake_script: FakeScript = None,
    schedule: ScheduleName = "",
) -> None:
    """Answer a run that waits for your OK and finish it, as `zwans schedule answer` does."""
    raise typer.Exit(
        _start(
            None,
            None,
            model,
            session,
            None,
            None,
            fake_script,
            schedule=schedule,
            answer=(call_id, answer),
        )
    )


@app.command("replay")
def replay_command(
    session: Annotated[
        str, typer.Argument(help="The session's id from `zwans sessions`, or its start.")
    ],
    out: Annotated[
        Path | None,
        typer.Option(
            "--out", "-o", help="Where to write it. Defaults to zwans-replay-<id>.html here."
        ),
    ] = None,
) -> None:
    """Write a session as one HTML file that plays it back, to share. Keys and tokens that
    look like secrets are masked, and your home folder shows as ~."""
    try:
        config, _ = load_settings()
    except ConfigError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    store = SessionStore(config.home / "sessions.db")
    try:
        info = store.get(session)
    except SessionError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    finally:
        store.close()
    page = replay.build(
        transcript.read(config.home / "transcripts" / f"{info.id}.jsonl"),
        title=info.label,
        model=info.model,
        workspace=races.project_of(config.home, info.workspace),
        created_at=info.created_at,
        home=str(Path.home()),
    )
    target = out or Path(replay.filename(info.id))
    target.write_text(page, encoding="utf-8")
    typer.echo(f"Wrote {target} ({len(page.encode()) / 1024:,.0f} KB). Open it in any browser.")


@app.command()
def sessions(limit: Annotated[int, typer.Option(min=1, help="How many to list.")] = 20) -> None:
    """List saved sessions, most recent first."""
    _tolerate_unprintable_text()  # titles and shortened folders can hold any character
    try:
        config, _ = load_settings()
    except ConfigError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    store = SessionStore(config.home / "sessions.db")
    found = store.recent(limit)
    store.close()
    if not found:
        typer.echo("No saved sessions yet.")
    for info in found:
        when = info.updated_at.replace("T", " ")[:16]
        dollars = float(info.usage.get("dollars", 0.0))
        turns = f"{info.turns:>4} {'turn' if info.turns == 1 else 'turns':<5}"
        folder = _short_path(printable(info.workspace), WORKSPACE_WIDTH)
        line = f"{info.id}  {when}  {turns}  ${dollars:7.4f}  {folder:<{WORKSPACE_WIDTH}}"
        # A title is the start of a prompt, which may have come from the web UI or a script.
        typer.echo(f"{line}  {printable(info.label)}".rstrip())


@app.command()
def models(
    provider: Annotated[
        str | None,
        typer.Argument(help="Only this provider, asking it for its whole list (as openrouter)."),
    ] = None,
) -> None:
    """List the models Zwans can use, by where they run."""
    try:
        config, env = load_settings()
        listings = asyncio.run(
            list_all(config, env, only=provider, timeout=5.0 if provider else 2.0)
        )
    except ConfigError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    for listing in listings:
        state = (
            typer.style("ready", fg="green")
            if listing.ready
            else typer.style("not ready", dim=True)
        )
        note = f" ({listing.note})" if listing.note else ""
        typer.echo(f"{typer.style(listing.provider, bold=True)}: {listing.about}, {state}{note}")
        for name in listing.models:
            about = listing.details[name].line if name in listing.details else ""
            typer.echo(f"  {name}" + (typer.style(f"  {about}", dim=True) if about else ""))
        if listing.older:
            typer.secho(f"  older: {', '.join(listing.older)}", dim=True)
    if provider is None:
        typer.secho(
            '\nUse one with --model, /model, or model = "..." in the config. Other providers\' '
            "models are <provider>/<model ID>; add your own under [providers.<name>].\n"
            "`zwans recommend` says which local model suits this machine.",
            dim=True,
        )


@app.command()
def recommend(
    measure: Annotated[
        bool,
        typer.Option(
            "--measure",
            help="Time each local model that fits with a short prompt. A minute or two; "
            "each model is loaded, timed and unloaded in turn.",
        ),
    ] = False,
) -> None:
    """Check this machine and say which local model suits it."""
    try:
        config, env = load_settings()
        here = machine.detect()
        listings = asyncio.run(list_all(config, env, machine=here))
        if measure:
            _time_models(config, env, listings)
            listings = asyncio.run(list_all(config, env, machine=here))
    except ConfigError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    typer.echo(f"{typer.style('This machine', bold=True)}: {here.summary}")
    if here.disk_free is not None:
        typer.secho(f"  {machine.gigabytes(here.disk_free)} of disk free", dim=True)
    local = [listing for listing in listings if listing.local and listing.details]
    untimed = False
    if not local:
        typer.echo("\nNo local server answered. Start Ollama, then run this again.")
    for listing in local:
        typer.echo(f"\n{typer.style(listing.provider, bold=True)}: {listing.about}")
        for name, details in listing.details.items():
            typer.echo(f"  {name}" + typer.style(f"  {details.line}", dim=True))
            if details.fit and details.fit != "fits":
                typer.secho(f"    {details.fit_note}", dim=True)
            untimed = untimed or (details.speed is None and details.fit not in ("", "too big"))
    pick = pick_local(listings, here)
    if pick.use:
        typer.echo(f"\n{typer.style('Use', bold=True)} {typer.style(pick.use, fg='green')}")
        typer.secho(f"  {pick.why}", dim=True)
        typer.secho(f'  zwans --model {pick.use}, or model = "{pick.use}" in the config', dim=True)
    elif pick.why:
        typer.echo(f"\n{pick.why}")
    if pick.pull:
        typer.echo(f"\n{typer.style('Worth pulling', bold=True)}")
        for item in pick.pull:
            kinds = " · ".join([*item.kinds, "tools", disk_size(item.size), item.fit])
            typer.echo(f"  ollama pull {item.name}" + typer.style(f"  {kinds}", dim=True))
            typer.secho(f"    {item.fit_note}", dim=True)
        typer.secho(f"  From a short list kept by hand, last checked {CHECKED}.", dim=True)
    typer.secho(
        "\nWhether a model fits is an estimate from its size. Its speed is measured with a "
        "short prompt, and a long conversation runs slower."
        + ("\n`zwans recommend --measure` times the models that haven't been." if untimed else ""),
        dim=True,
    )


def _time_models(config: Config, env: Mapping[str, str], listings: Sequence[Listing]) -> None:
    """Time each of Ollama's models that could run here, saying how each went."""
    todo = [
        (name, details)
        for listing in listings
        if listing.provider == "ollama"
        for name, details in listing.details.items()
        if details.fit != "too big"
    ]
    if not todo:
        typer.echo("Nothing to time: Ollama has no model that fits this machine.\n")
    for name, details in todo:
        typer.echo(f"Timing {name}… ", nl=False)
        try:
            timed = asyncio.run(measure_local(config, env, name, details.digest))
        except (ConfigError, ProviderError) as exc:
            typer.secho(f"skipped. {exc}", fg="yellow")
            continue
        typer.echo(f"{rate(timed.speed)} tokens a second")
    if todo:
        typer.echo()


@app.command()
def agents(workspace: Workspace = Path(".")) -> None:
    """List the agent types: for subagents, and for /agent and --agent."""
    try:
        config, _ = load_settings()
    except ConfigError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(2) from exc
    found = find_agents(agent_folders(workspace.resolve(), config.home, config.builtin_agents))
    if not found:
        typer.echo("No agent types.")
    for agent in found:
        where = "comes with Zwans" if agent.path.is_relative_to(BUILTIN_AGENTS) else ""
        where = where or _short_path(str(agent.path), 60)
        details = [
            agent.model or "the subagent model",
            ", ".join(agent.tools) if agent.tools else "all tools",
        ]
        if agent.max_steps:
            details.append(f"{agent.max_steps} steps")
        if agent.permissions:
            details.append(f"at most {agent.permissions} mode")
        if agent.mode != "all":
            details.append("subagent only" if agent.mode == "subagent" else "/agent only")
        typer.echo(f"{typer.style(agent.name, bold=True)} ({'; '.join(details)})")
        typer.echo(f"  {agent.description}")
        typer.secho(f"  {where}", dim=True)
    typer.secho(
        "\nAdd your own as .zwans/agents/<name>.md in a project, or in ~/.zwans/agents/.",
        dim=True,
    )


def _short_path(path: str, width: int) -> str:
    """`path` with the home folder as ~, and its start left out if it's still too long."""
    home = str(Path.home())
    if path == home or path.startswith(home + os.sep):
        path = "~" + path[len(home) :]
    return path if len(path) <= width else "…" + path[-(width - 1) :]


@app.command()
def attach(
    session: Annotated[
        str | None,
        typer.Argument(help="A session's id, or its start. Leave it out for a new session."),
    ] = None,
    workspace: Workspace = Path("."),
    mode: PermissionMode = None,
) -> None:
    """Follow and drive a session in a running `zwans serve`, alongside the web UI: one that's
    open there, a saved one, or a new one in --workspace."""
    config, _ = load_settings()
    server = read_server_file(config.home)
    if server is None:
        typer.secho("No Zwans server is running. Start one with `zwans serve`.", fg="red", err=True)
        raise typer.Exit(2)
    url, token = str(server["url"]), str(server["token"])
    try:
        status = open_remote(url, token, session, workspace, mode.value if mode else None)
    except AttachError as exc:  # its detail can name the workspace or the session asked for
        typer.secho(printable(str(exc)), fg="red", err=True)
        raise typer.Exit(2) from exc
    label = f"{status['model']} | mode {status['mode']} | {status['workspace']}"
    typer.secho(printable(f"Attached to {status['id']} | {label}"), dim=True)
    for warning in status.get("warnings", []):  # such as an MCP server's error
        typer.secho(printable(str(warning)), fg="yellow")
    typer.secho(
        "Type a task. Ctrl+C stops a running turn; with nothing running, Ctrl+C or 'exit' "
        "detaches and the session carries on in the server.",
        dim=True,
    )
    try:
        asyncio.run(Attached(url, token, str(status["id"])).run())
    except KeyboardInterrupt:
        pass  # Windows, where Ctrl+C can't be caught to interrupt the turn instead
    except OSError as exc:
        typer.secho(f"Lost the connection to {url}: {exc}", fg="red", err=True)
        raise typer.Exit(1) from exc
    typer.secho(f"\nDetached. Session {status['id']} is still open in {url}/", dim=True)


def _start(
    task: str | None,
    given_workspace: Path | None,
    model: str | None,
    resume: str | None,
    rewind: int | None,
    mode: ModeName | None,
    fake_script: Path | None,
    agent: str | None = None,
    schedule: str = "",
    answer: tuple[str, Approval] | None = None,
    full: bool = False,
    demo: bool = False,
    report: JsonRun | None = None,
) -> int:
    """`schedule` is set for a schedule's run, with nobody there. `answer` is one to the call
    a session waits on, which is all this then does: finish that turn. `report` writes the run
    as JSON (output.py), and then nobody is asked anything, even at a terminal. `full`
    asks for the full-screen interface, as the config can."""

    def fail(message: str) -> int:
        typer.secho(message, fg="red", err=True)
        if report is not None:
            report.error = message
        return 2

    _tolerate_unprintable_text()
    if rewind is not None and resume is None:
        return fail("--rewind only works together with --resume.")
    try:
        config, env = load_settings()
    except ConfigError as exc:
        return fail(str(exc))
    alone = task is None and answer is None and report is None
    if alone and (full or config.interface == "full"):
        # Imported only here: it's a good part of prompt_toolkit, and no other command needs it.
        from zwans.cli.tui import terminal
        from zwans.cli.tui.app import Options
        from zwans.cli.tui.app import run as run_full

        if terminal.can_show(env):
            return run_full(
                config,
                env,
                Options(
                    given_workspace or Path("."),
                    resume,
                    rewind,
                    model,
                    mode.value if mode else None,
                    agent,
                    fake_script,
                    demo,
                ),
            )
    ask = can_prompt() and not schedule and report is None
    # /clear, /resume and /undo close the session and open another, so this can go round again.
    switch: Reopen | None = None  # how the last session ended, when it was switched away from
    left: str | None = None  # that session's id
    files_kept = rewind is not None  # --rewind leaves the files; /rewind and /undo don't
    workspace = given_workspace or Path(".")
    # A resumed session keeps its own folder, so a -w given with --resume is ignored.
    ignored = given_workspace.resolve() if resume and given_workspace else None
    while True:
        try:
            opened = open_session(
                config,
                env,
                workspace=workspace,
                resume=resume,
                rewind=rewind,
                model=model,
                mode=mode.value if mode else None,
                approver=(asking := EchoingApprover() if ask else None),
                asker=asking.ask if asking is not None else None,
                listeners=[report.on_event if report else Renderer(spinner=True).on_event],
                policy_loader=load_with_trust if report is None else load_unasked,
                fake_script=fake_script,
                suggest=task is None and can_prompt(),  # a chat, with someone to type
                schedule=schedule,
            )
        except (ConfigError, SessionError, PolicyError) as exc:
            if left is None:
                return fail(str(exc))
            typer.secho(str(exc), fg="red", err=True)
            # Go back to the session that was open rather than quit in the middle of a chat.
            resume, rewind, switch, left = left, None, None, None
            continue
        if report is not None:
            report.begin(opened)
        if agent:
            try:
                choose_agent(opened, agent)
            except ConfigError as exc:
                asyncio.run(opened.close())
                return fail(str(exc))
        if ignored is not None and ignored != Path(opened.info.workspace):
            typer.secho(
                printable(
                    f"Session {opened.id} works in {opened.info.workspace}, so -w {ignored} "
                    "is ignored."
                ),
                fg="yellow",
                err=True,
            )
        scripted = fake_script is not None
        outcome = _run_session(opened, task, scripted, switch, files_kept, answer, report)
        if not isinstance(outcome, Reopen):
            return outcome
        workspace = Path(opened.info.workspace)
        resume, rewind = outcome.resume, outcome.rewind
        # A new session, or this one again, keeps the current model; another saved session
        # opens with its own.
        model = opened.model if resume in (None, opened.id) else None
        if opened.session.agent is not None and opened.session.agent.model:
            model = None  # choosing the agent again, below, brings its model back
        agent = opened.session.agent.name if opened.session.agent else None
        switch, left = outcome, opened.id
        files_kept, ignored = False, None


class EchoingApprover:
    """Asks in the terminal, with typing shown again: the chat hides it while a turn runs."""

    def __init__(self) -> None:
        # The chat's composer, holding what was typed ahead during the turn. That was typed
        # before the question, perhaps meant as its answer, so it mustn't be sent to the model
        # afterwards, where a stray "y" would answer whatever the model last asked.
        self.composer: Composer | None = None

    async def __call__(self, request: PermissionRequest) -> Approval:
        if self.composer is not None and self.composer.drop_typed_ahead():
            typer.secho("  What you typed before this question was dropped.", dim=True)
        with echoing():
            return await terminal_approver(request)

    async def ask(self, question: str, options: Sequence[str]) -> str | None:
        """The model's own question, asked the same way."""
        if self.composer is not None and self.composer.drop_typed_ahead():
            typer.secho("  What you typed before this question was dropped.", dim=True)
        with echoing():
            return terminal_question(question, options)


def _run_session(
    opened: OpenedSession,
    task: str | None,
    scripted: bool,
    switch: Reopen | None = None,
    files_kept: bool = False,
    answer: tuple[str, Approval] | None = None,
    report: JsonRun | None = None,
) -> int | Reopen:
    rewind = switch.rewind if switch is not None else None
    # The same session as before, so the banner would only repeat.
    rewound = rewind is not None or (switch is not None and switch.redone)
    if rewind is not None:
        typer.secho(f"Went back to before turn {rewind + 1}.", dim=True)
    elif not rewound:
        _banner(opened, scripted, files_kept)
        if opened.resumed and task is None and answer is None:
            _replay(opened)
    # One event loop for the whole session, so the API client's connections stay usable.
    # SIGTERM and SIGHUP (the terminal closing) still close the session, stopping its jobs.
    with SessionRunner() as runner:
        outcome: int | Reopen = 1
        started = False
        try:
            # Inside the try, so a signal or Ctrl+C while MCP servers or the container start
            # still closes whatever had started.
            try:
                tools, problems = runner.run(opened.start())
            except DockerError as exc:
                typer.secho(str(exc), fg="red", err=True)
                if report is not None:
                    report.error = str(exc)
                outcome = 2
                return outcome
            started = True
            for problem in problems:
                typer.secho(printable(f"MCP server skipped: {problem}"), fg="yellow", err=True)
            if opened.mcp is not None and not rewound:
                for name in opened.mcp.servers:
                    count = sum(t.connection.name == name for t in tools)
                    if count:
                        typer.secho(f"MCP {name}: {_count(count, 'tool')}", dim=True)
            if answer is not None:
                outcome = _carry_on(opened, runner, *answer)
            elif task is None:
                if opened.session.waiting is not None and can_prompt():
                    _answer_waiting(opened, runner)
                outcome = _chat(opened, runner, switch.draft if switch else "", hint=not rewound)
            else:
                outcome = _run_once(opened, runner, task)
                if report is not None:
                    runner.run(report.collect(opened))
            return outcome
        finally:
            runner.run_cleanup(opened.close())
            if started:  # one that never started has nothing to report
                _report_leaving(opened, outcome)


def _report_leaving(opened: OpenedSession, outcome: int | Reopen) -> None:
    if not isinstance(outcome, Reopen):  # only when leaving Zwans, not switching
        typer.secho(f"\nSession cost: {opened.meter.summary()}", dim=True)
        if not opened.empty:  # an empty session isn't kept
            typer.secho(f"To continue it: zwans --resume {opened.id}", dim=True)
    elif outcome.resume != opened.id and not opened.empty:
        # Switching to another, so say what this one cost. An empty one is gone, and cost nothing.
        typer.secho(f"Left {opened.id}, which cost {opened.meter.summary()}.", dim=True)


def _banner(opened: OpenedSession, scripted: bool, files_kept: bool = False) -> None:
    for path in opened.instructions:
        typer.secho(printable(f"Following {path}"), dim=True)
    config, info = opened.config, opened.info
    label = "scripted responses" if scripted else f"{opened.model}, effort {config.effort}"
    label += f" | {config.executor}"
    mode = opened.policy.policy.mode
    # The folder's name and the title (the first prompt's start) can hold any character.
    banner = f"Zwans {__version__} | {label} | mode {mode} | {info.workspace}"
    typer.secho(printable(banner), dim=True)
    if opened.resumed:
        resumed = f"Resumed {info.id} after {_count(info.turns, 'turn')}: {info.title}"
        typer.secho(printable(resumed), dim=True)
        if files_kept:
            typer.secho(
                f"Turns after turn {info.turns} were dropped from the conversation. The files "
                "were left as they are.",
                dim=True,
            )
    if opened.repaired:
        typer.secho("Its last turn was cut off mid-tool; those calls are marked unfinished.")


def _replay(opened: OpenedSession) -> None:
    """Show the last few turns of a resumed session again, so it's clear where it left off."""
    session = opened.session
    first = session.turn - REPLAYED_TURNS + 1
    start = next(
        (i for i, m in enumerate(session.messages) if m.turn is not None and m.turn >= first),
        len(session.messages),
    )
    if start > 0:
        typer.secho("(Earlier turns aren't shown.)", dim=True)
    renderer = Renderer()  # its own, so these lines aren't mixed up with the live ones
    prompted: set[int | None] = set()  # turns whose prompt is shown: later texts are notes
    for message in session.messages[start:]:
        for block in message.content:
            if isinstance(block, TextBlock) and message.role == "assistant":
                renderer.on_event(TextDelta(text=block.text))
            elif isinstance(block, TextBlock) and block.text.startswith(SUMMARY_HEADER):
                prompted.add(message.turn)  # that turn's prompt is in the summary
                typer.secho("[Older messages were summarized here]", fg="magenta")
            elif isinstance(block, TextBlock) and message.turn not in prompted:
                prompted.add(message.turn)
                # The prompt may have come from the web UI, another terminal or a script.
                typer.secho(f"\n> {printable(block.text.split(MENTIONED)[0])}", bold=True)
            elif isinstance(block, TextBlock):  # such as a stop hook's, sent back to the model
                note = block.text.splitlines()[0] if block.text else ""
                typer.secho(f"  {printable(note)}", dim=True)
            elif isinstance(block, ToolUseBlock):
                renderer.on_event(
                    ToolCallRequested(call_id=block.id, name=block.name, args=block.input)
                )
            elif isinstance(block, ToolResultBlock):
                result = block.text()
                renderer.on_event(
                    ToolResult(call_id=block.tool_use_id, content=result, is_error=block.is_error)
                )
        renderer.on_event(TurnEnded(stop_reason="end_turn"))  # ends its last line


def _chat(
    opened: OpenedSession, runner: asyncio.Runner, draft: str = "", hint: bool = True
) -> int | Reopen:
    workspace = Path(opened.info.workspace)
    commands = Commands(opened)
    custom, problems = commands.custom()
    for problem in problems:
        typer.secho(printable(problem), fg="yellow")
    composer: Composer | None = None
    keys: Input | None = None  # the composer's, whose typed-ahead keys may need dropping
    if can_prompt():
        keys = create_input()
        composer = Composer(
            [*COMMANDS, *(Command(c.name, c.description, c.args) for c in custom.values())],
            workspace,
            opened.config.home / "history",
            status=lambda: _status(opened),
            input=keys,
            on_typing=opened.session.warm if opened.config.warm_up else None,
        )
        opened.session.listeners.append(composer.on_event)
        approver = opened.session.permissions.approver if opened.session.permissions else None
        if isinstance(approver, EchoingApprover):
            approver.composer = composer
        if hint:
            typer.secho(
                "Type a task, or /help. Ctrl+C stops a running turn; Ctrl+D quits.", dim=True
            )
    while True:
        command: CustomCommand | None = None  # the command of your own being sent, if any
        # What was typed, before a command's text or an @file's contents take its place.
        try:
            if composer is not None:
                typer.echo()
                line = runner.run(composer.read(draft)).strip()
                draft = ""
            else:
                line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            return 0
        if line in ("exit", "quit"):
            return 0
        if not line:
            continue
        typed = line
        if is_command(line):
            try:
                with _typing_ahead(composer, runner):  # /compact and /loop can take a while
                    outcome = runner.run(commands.run(line))
            except KeyboardInterrupt:
                typer.secho("Interrupted. The conversation is kept, so carry on.", fg="yellow")
                continue
            if isinstance(outcome, Quit):
                return 0
            if isinstance(outcome, Reopen):
                return outcome
            if not isinstance(outcome, Send):
                continue
            line = outcome.text  # a command of your own: its text goes to the model
            command = outcome.command
        mentions = expand_mentions(line, workspace, opened.chat)
        for problem in mentions.problems:
            typer.secho(problem, fg="yellow")
        if mentions.files:
            typer.secho(f"Sending {', '.join(mentions.files)} with it.", dim=True)
            if opened.session.permissions is not None:
                # File contents may carry instructions, just as when the model reads them.
                opened.session.permissions.observe("Read", is_error=False)
        checkpoint_problem = opened.checkpoints.problem if opened.checkpoints else None
        turns = opened.session.turn
        try:
            with _typing_ahead(composer, runner), _command_turn(opened, command):
                sent = (mentions.text, mentions.images, mentions.attached, typed)
                runner.run(opened.session.send(*sent))
        except KeyboardInterrupt:
            typer.secho("Interrupted. The conversation is kept, so carry on.", fg="yellow")
        except ConfigError as exc:  # the command's agent or model can't be used
            typer.secho(printable(str(exc)), fg="yellow")
            continue
        command = None
        failed = opened.session.turn == turns
        if failed and composer is not None:
            draft = line  # it failed before the model answered, so it wasn't kept
            typer.secho("Your message is back in the input, to send again.", dim=True)
        # Lines typed ahead were meant to follow this message, so they'd go without it, or
        # merge with it back in the input.
        if keys is not None and failed and get_typeahead(keys):  # which takes them out
            typer.secho("What you typed during the turn was dropped, as it failed.", dim=True)
        if opened.checkpoints and opened.checkpoints.problem != checkpoint_problem:
            typer.secho(str(opened.checkpoints.problem), fg="yellow")
        _print_turn(opened)
        if composer is not None and composer.suggestions:
            steps = " · ".join(composer.suggestions)
            typer.secho(f"Next: {steps}  (→ fills in the first)", dim=True)
        if opened.session.planning and not failed:
            typer.secho(
                "Plan mode: /go carries this out, a message changes the plan, /plan off leaves.",
                dim=True,
            )


def _command_turn(
    opened: OpenedSession, command: CustomCommand | None
) -> AbstractContextManager[None]:
    return command_turn(opened, command) if command else nullcontext()


def _typing_ahead(
    composer: Composer | None, runner: asyncio.Runner
) -> AbstractContextManager[None]:
    return composer.typing_ahead(runner.get_loop()) if composer else nullcontext()


def _status(opened: OpenedSession) -> str:
    mode = "plan mode" if opened.session.planning else opened.policy.policy.mode
    context = opened.session.context_tokens()
    dollars = opened.meter.session_dollars
    return f"{opened.model} · {mode} · context {context / 1000:.0f}k · ${dollars:.2f}"


def _run_once(opened: OpenedSession, runner: asyncio.Runner, task: str) -> int:
    refused = _refusals(opened)
    try:
        stop_reason = runner.run(opened.session.send(task, said=task))
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    _print_turn(opened)
    return _exit_code(stop_reason, refused)


def _refusals(opened: OpenedSession, answered: str = "") -> list[str]:
    """The calls refused from now on, by id, when nobody is there to ask; empty otherwise, as
    then the person refused them. The one they `answered` doesn't count either."""
    refused: list[str] = []
    permissions = opened.session.permissions

    def on_event(event: Event) -> None:
        event = unwrap(event)
        if isinstance(event, PermissionDenied) and event.call_id != answered:
            refused.append(event.call_id)

    if permissions is not None and permissions.approver is None:
        opened.session.listeners.append(on_event)
    return refused


def _exit_code(stop_reason: str, refused: Sequence[str] = ()) -> int:
    if stop_reason == "end_turn" and refused:
        calls = "1 call was" if len(refused) == 1 else f"{len(refused)} calls were"
        typer.secho(
            f"{calls} refused, so check what it did: exit code {EXIT_REFUSED}.",
            fg="yellow",
            err=True,
        )
        return EXIT_REFUSED
    return {"end_turn": 0, "waiting": EXIT_WAITING}.get(stop_reason, 1)


def _carry_on(
    opened: OpenedSession, runner: asyncio.Runner, call_id: str, approval: Approval
) -> int:
    """Finish the turn that waited for this answer."""
    session = opened.session
    try:
        if session.waiting is None or session.waiting.call_id != call_id:
            raise AnsweredElsewhere
        waiting = session.take_waiting()
    except AnsweredElsewhere as exc:
        typer.secho(str(exc), fg="yellow", err=True)
        return 2
    refused = _refusals(opened, answered=call_id)
    try:
        stop_reason = runner.run(session.carry_on(waiting, approval))
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    _print_turn(opened)
    return _exit_code(stop_reason, refused)


def _answer_waiting(opened: OpenedSession, runner: asyncio.Runner) -> None:
    """The session stopped at a call that needs the person's OK: ask them, now they're here."""
    waiting = opened.session.waiting
    assert waiting is not None
    typer.secho(f"\nIt stopped on {waiting.asked()} to ask you:", dim=True)
    approval = ask_waiting(waiting)
    if approval is None:
        typer.secho("Left waiting. If you send a message instead, it isn't run.", dim=True)
        return
    if _carry_on(opened, runner, waiting.call_id, approval) == EXIT_INTERRUPTED:
        typer.secho("Interrupted. The conversation is kept, so carry on.", fg="yellow")


def _print_turn(opened: OpenedSession) -> None:
    context = f"context about {opened.session.context_tokens():,} tokens"
    hits = f"{opened.meter.cache_hit_rate:.0%} of input from cache so far"
    typer.secho(f"Turn cost ${opened.meter.turn_dollars:.4f}, {context}, {hits}", dim=True)


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _tolerate_unprintable_text() -> None:
    """Show characters the terminal can't encode as "?" instead of crashing on them."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")
