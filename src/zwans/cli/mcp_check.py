"""`zwans mcp`: start each MCP server in the config and list its tools, as a check that
they work before a session depends on them.

Each server is started as a session would start it, in the workspace given, and closed
again. Its tools are listed with whether the server marks them read-only: the others are
judged by the policy as changes, so they ask in ask mode. A server that doesn't start says
why, and where its log is.

`zwans mcp login <name>` signs in to one that needs it, in the browser (mcp/oauth.py), and
`zwans mcp logout <name>` forgets that. Only a person at a terminal can sign in: the agent
can run commands too, and none of them should open a browser.
"""

import asyncio
import threading
import webbrowser
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

import typer

from zwans.cli.approval import can_prompt
from zwans.cli.terminal_text import printable
from zwans.config import Config, ConfigError, load_settings
from zwans.mcp.client import McpError
from zwans.mcp.oauth import login_command, sign_out
from zwans.mcp.tokens import TokenStore
from zwans.mcp.tools import McpServers, McpTool, address, login

MAX_DESCRIPTION = 90

mcp_app = typer.Typer(help="Check the MCP servers in the config, and sign in to them.")

ServerName = Annotated[str, typer.Argument(help="The server's name in the config.")]


def _settings() -> tuple[Config, dict[str, str]]:
    try:
        return load_settings()
    except ConfigError as exc:
        raise _fail(exc) from exc


def _fail(why: Exception | str) -> typer.Exit:
    typer.secho(printable(str(why)), fg="red", err=True)
    return typer.Exit(2)


@mcp_app.callback(invoke_without_command=True)
def check_command(
    context: typer.Context,
    workspace: Annotated[
        Path,
        typer.Option(
            "--workspace", "-w", exists=True, file_okay=False, help="Folder the agent works in."
        ),
    ] = Path("."),
) -> None:
    """Start each MCP server in the config and list its tools, to check they work."""
    if context.invoked_subcommand is None:
        config, env = _settings()
        raise typer.Exit(check_servers(config, env, workspace))


@mcp_app.command("login")
def login_to(name: ServerName) -> None:
    """Sign in to a server, in your browser."""
    config, env = _settings()
    if name not in config.mcp_servers:
        raise _fail(_unknown(name, config))
    if not can_prompt():
        raise _fail("Signing in opens your browser, so run this in a terminal yourself.")

    async def sign_in() -> None:
        signing_in = login(name, config.mcp_servers[name], env, TokenStore(config.home))
        try:
            page = await signing_in.begin()
            typer.echo(f"Opening {urlsplit(page).netloc} to sign in to {printable(name)}.")
            if signing_in.scope:
                typer.secho(f"Asking for: {signing_in.scope}", dim=True)
            typer.secho(f"If no browser opens, go to:\n{page}", dim=True)
            # In a thread, since some browsers hold on to this until they're closed, and
            # Zwans has to be listening when the page sends them back.
            threading.Thread(target=webbrowser.open, args=(page,), daemon=True).start()
            await signing_in.finish()
        finally:
            await signing_in.close()

    try:
        asyncio.run(sign_in())
    except McpError as exc:
        raise _fail(exc) from exc
    except KeyboardInterrupt:
        raise typer.Exit(130) from None
    typer.secho(f"Signed in to {printable(name)}.", fg="green")


@mcp_app.command("logout")
def logout_of(name: ServerName) -> None:
    """Forget the sign-in to a server, here and with the service that gave it."""
    config, env = _settings()
    store = TokenStore(config.home)
    found = {saved.url: saved for saved in store.named(name)}  # its address may have changed
    server = config.mcp_servers.get(name)
    if server is not None and server.url is not None:
        saved = store.load(address(server, env)[0])
        if saved is not None:
            found[saved.url] = saved
    if not found:
        if server is None:
            raise _fail(_unknown(name, config))
        typer.echo(f"You weren't signed in to {printable(name)}.")
        return

    async def forget() -> None:
        for saved in found.values():
            await sign_out(saved, store)

    asyncio.run(forget())
    typer.echo(f"Signed out of {printable(name)}.")


def _unknown(name: str, config: Config) -> str:
    names = ", ".join(config.mcp_servers) or "none"
    return f"There's no MCP server named {name} in the config (it has: {names})."


def check_servers(config: Config, env: dict[str, str], workspace: Path) -> int:
    """List each server's tools; returns 1 when one didn't start, else 0."""
    if not config.mcp_servers:
        typer.echo(
            "No MCP servers are set up. Add one to ~/.zwans/config.toml as "
            '[mcp_servers.name] with command = "..." and args = [...].'
        )
        return 0
    log_dir = config.home / "mcp-logs"
    sign_ins = TokenStore(config.home)
    servers = McpServers(config.mcp_servers, workspace.resolve(), env, log_dir, sign_ins)

    async def start() -> tuple[list[McpTool], list[str]]:
        try:
            _, problems = await servers.start()
            return list(servers.tools.values()), problems
        finally:
            await servers.close()

    tools, reported = asyncio.run(start())
    problems = _problems(list(config.mcp_servers), tools, reported)
    for name in config.mcp_servers:
        own = [tool for tool in tools if tool.server == name]
        signed_in = servers.sign_in_state(name)
        if name in problems and signed_in == "needed":
            typer.echo(f"{typer.style(name, bold=True)}: {typer.style('sign in', fg='yellow')}")
            typer.echo(printable(f"  Run: {login_command(name)}"))
            continue
        if name in problems:
            typer.echo(f"{typer.style(name, bold=True)}: {typer.style('not started', fg='red')}")
            typer.secho(printable(f"  {problems[name]}"), fg="red")
            if config.mcp_servers[name].url is None:
                typer.secho(f"  Its log: {log_dir / f'{name}.log'}", dim=True)
            continue
        changing = sum(not tool.read_only for tool in own)
        note = f", {changing} that can change things" if changing else ", all read-only"
        if signed_in == "signed_in":
            note += ", signed in"
        typer.echo(
            f"{typer.style(name, bold=True)}: {typer.style('ready', fg='green')}, "
            f"{len(own)} tool{'s' if len(own) != 1 else ''}{note}"
        )
        for tool in sorted(own, key=lambda t: t.name):
            mark = "  " if tool.read_only else typer.style("✎ ", fg="yellow")
            about = tool.description.removeprefix(f"From the {name} MCP server. ")
            about = about.split("\n", 1)[0]
            if len(about) > MAX_DESCRIPTION:
                about = about[: MAX_DESCRIPTION - 1] + "…"
            typer.echo(printable(f"  {mark}{tool.name}  {about}"))
    if any(not tool.read_only for tool in tools):
        typer.secho(
            "✎ marks tools the server doesn't call read-only; the policy treats them as "
            "changes, so in ask mode they ask first.",
            dim=True,
        )
    return 1 if problems else 0


def _problems(names: list[str], tools: list[McpTool], reported: list[str]) -> dict[str, str]:
    """Why each server that listed no tools didn't start. The client's messages start with
    the server's name."""
    started = {tool.server for tool in tools}
    found: dict[str, str] = {}
    for name in names:
        if name in started:
            continue
        said = next((r for r in reported if r.startswith((f"{name}:", f"{name} "))), None)
        found[name] = said or "It started but offered no tools."
    return found
