"""`zwans session export|import|fork`: sessions to and from portable files, and forks."""

import asyncio
import json
import sys
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from zwans import copies
from zwans.cli.terminal_text import printable
from zwans.config import Config, ConfigError, load_settings
from zwans.store import SessionError

session_app = typer.Typer(
    help="Export a session to a JSON file, import one, or fork one at a turn.",
    no_args_is_help=True,
)


@session_app.command("export")
def export_session(
    session: Annotated[str, typer.Argument(help="The session's id from `zwans sessions`.")],
    out: Annotated[
        Path | None,
        typer.Option("--out", "-o", help="Where to write it. Defaults to standard output."),
    ] = None,
) -> None:
    """Write a session (messages, events, title, model, folder) as portable JSON, with keys
    and tokens that look like secrets masked: zwans session export ID > session.json"""
    config = _config()
    try:
        record = copies.export(config, session)
    except SessionError as exc:
        _fail(str(exc))
    text = json.dumps(record, ensure_ascii=False, indent=1) + "\n"
    if out is None:
        sys.stdout.write(text)
        return
    out.write_text(text, encoding="utf-8")
    typer.echo(f"Wrote {out} ({len(text.encode()) / 1024:,.0f} KB).", err=True)


@session_app.command("import")
def import_session(
    file: Annotated[
        Path,
        typer.Argument(
            help="A file `zwans session export` wrote, or - to read it from standard input."
        ),
    ],
    workspace: Annotated[
        Path | None,
        typer.Option(
            "--workspace",
            "-w",
            file_okay=False,
            help="The folder it works in here. Defaults to the one it worked in, if it's here.",
        ),
    ] = None,
) -> None:
    """Make a new session from an exported one. It costs nothing until it's used."""
    config = _config()
    try:
        text = sys.stdin.read() if str(file) == "-" else file.read_text(encoding="utf-8")
        data = json.loads(text)
    except (OSError, UnicodeDecodeError) as exc:
        _fail(f"Couldn't read {file}: {exc}")
    except ValueError as exc:
        _fail(f"{file} isn't JSON: {exc}")
    try:
        info = copies.import_session(config, data, workspace)
    except copies.NoWorkspace as exc:
        _fail(f"{exc} Give one with --workspace.")
    except copies.CopyError as exc:
        _fail(str(exc))
    typer.echo(printable(f"Imported as {info.id}: {info.label} ({info.turns} turns)"))
    typer.secho(f"Continue it with: zwans --resume {info.id}", dim=True)


@session_app.command("fork")
def fork_session(
    session: Annotated[str, typer.Argument(help="The session's id from `zwans sessions`.")],
    turn: Annotated[
        int | None,
        typer.Option(
            help="Keep the conversation up to the end of this turn. Defaults to the last."
        ),
    ] = None,
    keep_files: Annotated[
        bool,
        typer.Option(
            "--keep-files",
            help="Leave the workspace's files as they are, rather than as they were after --turn.",
        ),
    ] = False,
) -> None:
    """Start a new session from another, with its conversation up to a turn. Forking at an
    earlier turn puts the files back as they were then, unless --keep-files."""
    config = _config()
    try:
        forked = asyncio.run(copies.fork(config, session, turn, files=not keep_files))
    except copies.CopyError as exc:
        _fail(str(exc))
    typer.echo(printable(f"Forked into {forked.info.id}: {forked.info.title}"))
    if forked.put_back:
        typer.secho(
            f"The files went back as they were after turn {forked.turn} ({len(forked.changes)} "
            "changed). /redo in the fork brings the later turns' changes back.",
            dim=True,
        )
    typer.secho(f"Continue it with: zwans --resume {forked.info.id}", dim=True)


def _config() -> Config:
    try:
        config, _ = load_settings()
    except ConfigError as exc:
        _fail(str(exc))
    return config


def _fail(message: str) -> NoReturn:
    typer.secho(printable(message), fg="red", err=True)
    raise typer.Exit(2)
