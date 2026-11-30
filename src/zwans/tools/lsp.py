"""The Lsp tool: ask the project's language server about the code.

References and Outline go by names and by reading the text, which is fast and needs nothing
installed, but can't tell two things with the same name apart or say what type a value has.
A language server knows: where a name is defined, every place that one thing is used, its
type and documentation, and what a file defines. This puts those questions to the server
Zwans starts for the file's language (lsp/servers.py).

The policy judges the server's command the first time it starts, as it would the same
command run with Bash; after that a call only reads, so it needs no permission.

Renaming by meaning changes files, so it isn't here but in Rename (refs.py), whose edits the
policy judges file by file; `plan_rename` is what it asks the server with.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from zwans.executor.local import LocalExecutor
from zwans.lsp.client import LspClient, LspError, from_utf16, utf16_column
from zwans.lsp.edits import EditRefused, FileChange, plan
from zwans.lsp.servers import BUILT_IN, LanguageServers, ServerSpec, describe
from zwans.tools.base import ToolContext, ToolError, ToolOutput

MAX_SHOWN = 100  # locations or symbols listed
MAX_HOVER_CHARS = 4_000

Operation = Literal[
    "definition", "references", "hover", "symbols", "workspace_symbols", "diagnostics"
]
NEEDS = {  # the server capability each operation needs
    "definition": "definitionProvider",
    "references": "referencesProvider",
    "hover": "hoverProvider",
    "symbols": "documentSymbolProvider",
    "workspace_symbols": "workspaceSymbolProvider",
}
INSTALL = {
    "pyright": "pip install pyright, or npm install -g pyright",
    "typescript": "npm install -g typescript typescript-language-server",
    "gopls": "go install golang.org/x/tools/gopls@latest",
    "rust-analyzer": "rustup component add rust-analyzer",
    "clangd": "install clangd with LLVM",
}
KINDS = (
    "",
    "file",
    "module",
    "namespace",
    "package",
    "class",
    "method",
    "property",
    "field",
    "constructor",
    "enum",
    "interface",
    "function",
    "variable",
    "constant",
    "string",
    "number",
    "boolean",
    "array",
    "object",
    "key",
    "null",
    "enum member",
    "struct",
    "event",
    "operator",
    "type parameter",
)


class LspInput(BaseModel):
    operation: Operation = Field(
        description="definition: where the name is defined. references: every place that "
        "same thing is used. hover: its type and documentation. symbols: what the file "
        "defines, with line numbers. workspace_symbols: definitions across the project whose "
        "name matches query. diagnostics: the errors the server reports for the file now."
    )
    path: str = Field(
        description="The file, relative to the workspace. For workspace_symbols, any file "
        "in the language to search."
    )
    line: int | None = Field(
        default=None,
        ge=1,
        description="The line the name is on (1-based), for definition, references and hover.",
    )
    symbol: str | None = Field(
        default=None, description="The name on that line to ask about, as written there."
    )
    column: int | None = Field(
        default=None, ge=1, description="Instead of symbol: the column on the line (1-based)."
    )
    query: str = Field(default="", description="For workspace_symbols: the name, or part of it.")


class LspTool:
    name = "Lsp"
    description = (
        "Ask the language server for the file's language (pyright, typescript-language-"
        "server, gopls, rust-analyzer, clangd) about the code: where a name is defined, every "
        "place that same thing is used, its type and docs, what a file defines, or the errors "
        "in a file now. It goes by meaning, so unlike References it tells apart two things "
        "with the same name. Give the line and the name on it as written there. To rename "
        "by meaning, use Rename with line."
    )
    input_model = LspInput
    read_only = True

    def __init__(self, servers: LanguageServers) -> None:
        self.servers = servers

    def commands(self, args: dict[str, Any]) -> list[str]:
        """The server's command, for the policy to judge, when the call would start it; nothing
        to judge once the policy has allowed it."""
        path = args.get("path")
        spec = self.servers.spec_for(path) if isinstance(path, str) else None
        if spec is None or self.servers.approved(spec):
            return []
        return [spec.command_text]

    async def run(self, args: LspInput, ctx: ToolContext) -> ToolOutput:
        executor = ctx.executor
        if not isinstance(executor, LocalExecutor) or executor.root != self.servers.root:
            raise ToolError("Language servers aren't available here: use References instead.")
        relative = executor.relative(args.path)
        file = self.servers.root / relative
        spec = self.servers.spec_for(relative)
        if spec is None:
            raise ToolError(_none_for(relative))
        self.servers.approve(spec)  # the policy allowed this call, and with it the server
        try:
            if args.operation == "diagnostics":
                return await self._diagnostics(relative, executor)
            client = await self.servers.client(spec, file, executor)
            capability = NEEDS[args.operation]
            if not client.capabilities.get(capability):
                raise ToolError(f"{spec.name} can't answer {args.operation}.")
            text = (await executor.read_bytes(relative)).decode("utf-8", "replace")
            await client.sync(file, text, spec.language_id(file))
            if args.operation == "symbols":
                return await self._symbols(client, file, relative)
            if args.operation == "workspace_symbols":
                return await self._workspace_symbols(client, args.query, executor)
            position = position_of(text, args.path, args.line, args.symbol, args.column)
            document = {"uri": client.uri(file)}
            params: dict[str, Any] = {"textDocument": document, "position": position}
            if args.operation == "hover":
                return _hover(await client.request("textDocument/hover", params))
            if args.operation == "references":
                params["context"] = {"includeDeclaration": True}
                found = await client.request("textDocument/references", params)
            else:
                found = await client.request("textDocument/definition", params)
        except LspError as exc:
            raise ToolError(str(exc)) from exc
        return ToolOutput(content=self._locations(found, client, executor, args.operation))

    async def _diagnostics(self, relative: str, executor: LocalExecutor) -> ToolOutput:
        found = await self.servers.errors(relative, executor)
        if found is None:
            raise ToolError(_none_for(relative))
        spec, errors, text = found
        if not errors:
            return ToolOutput(content=f"{spec.name} reports no errors in {relative}.")
        return ToolOutput(content=describe(spec, relative, errors, text, None))

    async def _symbols(self, client: LspClient, file: Path, relative: str) -> ToolOutput:
        found = await client.request(
            "textDocument/documentSymbol", {"textDocument": {"uri": client.uri(file)}}
        )
        rows: list[str] = []
        _symbol_rows(found if isinstance(found, list) else [], 0, rows)
        if not rows:
            return ToolOutput(content=f"No symbols found in {relative}.")
        return ToolOutput(content="\n".join(_capped(rows)))

    async def _workspace_symbols(
        self, client: LspClient, query: str, executor: LocalExecutor
    ) -> ToolOutput:
        if not query:
            raise ToolError("workspace_symbols needs a query: the name, or part of it.")
        found = await client.request("workspace/symbol", {"query": query})
        rows = []
        for symbol in found if isinstance(found, list) else []:
            location = symbol.get("location") or {}
            where = self._where(location, client, executor) if "range" in location else ""
            if not where and isinstance(location.get("uri"), str):
                where = self._shown(client.path(location["uri"]), executor)
            rows.append(f"{_kind(symbol)} {symbol.get('name', '?')}  {where}".rstrip())
        if not rows:
            return ToolOutput(content=f"No symbols match {query}.")
        return ToolOutput(content="\n".join(_capped(rows)))

    def _locations(
        self, found: Any, client: LspClient, executor: LocalExecutor, operation: str
    ) -> str:
        items = found if isinstance(found, list) else [found] if isinstance(found, dict) else []
        rows: list[str] = []
        for item in items:
            # A LocationLink names its target; a Location is the target.
            if "targetUri" in item:
                item = {"uri": item["targetUri"], "range": item.get("targetSelectionRange")}
            rows.append(self._where(item, client, executor, with_text=True))
        if not rows:
            return f"The server found no {operation} there."
        return "\n".join(_capped(list(dict.fromkeys(rows))))

    def _where(
        self,
        location: dict[str, Any],
        client: LspClient,
        executor: LocalExecutor,
        with_text: bool = False,
    ) -> str:
        path = client.path(str(location.get("uri", "")))
        start = (location.get("range") or {}).get("start") or {}
        line = int(start.get("line", 0) or 0)
        units = int(start.get("character", 0) or 0)
        shown = self._shown(path, executor)
        text = _line_text(path, line, executor)
        column = from_utf16(text, units) + 1 if text is not None else units + 1
        where = f"{shown}:{line + 1}:{column}"
        if with_text and text is not None and text.strip():
            where += f": {text.strip()[:200]}"
        return where

    def _shown(self, path: Path, executor: LocalExecutor) -> str:
        """A path as the model can use it: relative inside the workspace, as it is outside."""
        return executor.relative(str(path)) if executor.contains(str(path)) else str(path)


def _line_text(path: Path, line: int, executor: LocalExecutor) -> str | None:
    """A line of a file inside the workspace; None outside it, which is left alone."""
    if not executor.contains(str(path)):
        return None
    try:
        lines = executor.resolve(str(path)).read_text("utf-8", errors="replace").split("\n")
    except OSError:
        return None
    return lines[line] if 0 <= line < len(lines) else None


def position_of(
    text: str, path: str, line: int | None, symbol: str | None, column: int | None
) -> dict[str, int]:
    """Where on the line to ask, as LSP counts it, from the name given or the column."""
    if line is None:
        raise ToolError("Give line, and the symbol on it, for this operation.")
    lines = text.split("\n")
    if line > len(lines):
        raise ToolError(f"{path} has {len(lines)} lines, so there is no line {line}.")
    row = lines[line - 1]
    if symbol:
        match = re.search(rf"(?<!\w){re.escape(symbol)}(?!\w)", row)
        index = match.start() if match else row.find(symbol)
        if index < 0:
            raise ToolError(f"{symbol!r} isn't on line {line}, which reads: {row.strip()}")
    elif column is not None:
        index = min(column - 1, len(row))
    else:
        index = len(row) - len(row.lstrip())
    return {"line": line - 1, "character": utf16_column(row, index)}


@dataclass
class RenamePlan:
    server: str  # the server's name, for the report
    changes: list[FileChange]
    client: LspClient


async def plan_rename(
    servers: LanguageServers,
    executor: LocalExecutor,
    path: str,
    line: int,
    old: str,
    new: str,
) -> RenamePlan:
    """Ask the file's server to rename `old`, on that line, to `new`, and work out the edits
    without writing them. The server must have been allowed to start. Raises ToolError."""
    relative = executor.relative(path)
    file = servers.root / relative
    spec = servers.spec_for(relative)
    if spec is None:
        raise ToolError(_none_for(relative) + " Or leave out line to rename by name.")
    if not servers.approved(spec):
        raise ToolError(
            f"{spec.name} wasn't allowed to start, so Rename can't go by meaning here. Leave "
            "out line to rename by name."
        )
    try:
        client = await servers.client(spec, file, executor)
        provider = client.capabilities.get("renameProvider")
        if not provider:
            raise ToolError(f"{spec.name} can't rename. Leave out line to rename {old} by name.")
        await _refresh(client, servers, executor)
        text = (await executor.read_bytes(relative)).decode("utf-8", "replace")
        await client.sync(file, text, spec.language_id(file))
        position = position_of(text, relative, line, old, None)
        params: dict[str, Any] = {"textDocument": {"uri": client.uri(file)}, "position": position}
        # A server that can say whether there's anything to rename there is asked first.
        asks_first = isinstance(provider, dict) and provider.get("prepareProvider")
        if asks_first and await client.request("textDocument/prepareRename", params) is None:
            raise ToolError(f"{spec.name} says {old} on line {line} can't be renamed.")
        found = await client.request("textDocument/rename", {**params, "newName": new})
    except LspError as exc:
        raise ToolError(f"{spec.name} couldn't rename {old}: {exc}") from exc
    if found is None:
        raise ToolError(f"{spec.name} found nothing to rename at {old} on line {line}.")
    try:
        changes = await plan(found, client, executor)
    except EditRefused as exc:
        raise ToolError(str(exc)) from exc
    if not changes:
        raise ToolError(f"{spec.name} had no edits to make for renaming {old} to {new}.")
    return RenamePlan(spec.name, changes, client)


async def _refresh(client: LspClient, servers: LanguageServers, executor: LocalExecutor) -> None:
    """Bring the files the server has open into step with the workspace, which commands may
    have changed since, so its edits are made against what the files hold now."""
    for path in client.open_paths():
        if not executor.contains(str(path)):
            continue
        try:
            text = (await executor.read_bytes(str(path))).decode("utf-8", "replace")
        except OSError:
            continue  # gone: the edits would name it, and fail to read it
        spec = servers.spec_for(path)
        await client.sync(path, text, spec.language_id(path) if spec else "")


def _hover(found: Any) -> ToolOutput:
    contents = found.get("contents") if isinstance(found, dict) else None
    parts: list[str] = []
    for item in contents if isinstance(contents, list) else [contents]:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, dict) and isinstance(item.get("value"), str):
            parts.append(item["value"])
    text = "\n\n".join(part.strip() for part in parts if part.strip())
    if not text:
        return ToolOutput(content="The server has nothing to say about that.")
    if len(text) > MAX_HOVER_CHARS:
        text = text[:MAX_HOVER_CHARS] + "\n[... cut short]"
    return ToolOutput(content=text)


def _symbol_rows(symbols: list[Any], depth: int, rows: list[str]) -> None:
    for symbol in symbols:
        if not isinstance(symbol, dict):
            continue
        where = symbol.get("selectionRange") or symbol.get("range")
        if where is None:  # a SymbolInformation, which has a location instead
            where = (symbol.get("location") or {}).get("range")
        line = int(((where or {}).get("start") or {}).get("line", 0) or 0) + 1
        rows.append(f"{'  ' * depth}{line}: {_kind(symbol)} {symbol.get('name', '?')}")
        _symbol_rows(symbol.get("children") or [], depth + 1, rows)


def _kind(symbol: dict[str, Any]) -> str:
    kind = symbol.get("kind")
    return KINDS[kind] if isinstance(kind, int) and 0 < kind < len(KINDS) else "symbol"


def _capped(rows: list[str]) -> list[str]:
    if len(rows) <= MAX_SHOWN:
        return rows
    return [*rows[:MAX_SHOWN], f"({len(rows) - MAX_SHOWN} more not shown)"]


def _none_for(path: str) -> str:
    """Why there's no server for a file, and how to get one."""
    suffix = Path(path).suffix.lower()
    known: list[ServerSpec] = [spec for spec in BUILT_IN if suffix in spec.extensions]
    if not known:
        return f"Zwans knows no language server for {suffix or 'these'} files. Use References."
    hints = "; ".join(
        f"{spec.name}: {INSTALL[spec.name]}" for spec in known if spec.name in INSTALL
    )
    return f"No language server for {suffix} files is installed. To install one: {hints}."
