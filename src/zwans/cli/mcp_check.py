"""`zwans mcp`: start each MCP server in the config and list its tools, as a check that
they work before a session depends on them.

Each server is started as a session would start it, in the workspace given, and closed
again. Its tools are listed with whether the server marks them read-only: the others are
judged by the policy as changes, so they ask in ask mode. A server that doesn't start says
why, and where its log is.
"""

import asyncio
from pathlib import Path

import typer

from zwans.cli.terminal_text import printable
from zwans.config import Config
from zwans.mcp.tools import McpServers, McpTool

MAX_DESCRIPTION = 90


def check_servers(config: Config, env: dict[str, str], workspace: Path) -> int:
    """List each server's tools; returns 1 when one didn't start, else 0."""
    if not config.mcp_servers:
        typer.echo(
            "No MCP servers are set up. Add one to ~/.zwans/config.toml as "
            '[mcp_servers.name] with command = "..." and args = [...].'
        )
        return 0
    log_dir = config.home / "mcp-logs"
    servers = McpServers(config.mcp_servers, workspace.resolve(), env, log_dir)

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
        if name in problems:
            typer.echo(f"{typer.style(name, bold=True)}: {typer.style('not started', fg='red')}")
            typer.secho(printable(f"  {problems[name]}"), fg="red")
            typer.secho(f"  Its log: {log_dir / f'{name}.log'}", dim=True)
            continue
        changing = sum(not tool.read_only for tool in own)
        note = f", {changing} that can change things" if changing else ", all read-only"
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
