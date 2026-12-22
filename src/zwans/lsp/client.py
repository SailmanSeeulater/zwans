"""A language server client: JSON-RPC over a program's stdin and stdout.

Only what Zwans needs: start up, keep documents open and in step with the files, collect
the diagnostics the server publishes, and make the few requests the Lsp and Rename tools
send. Requests the server makes of the client are answered with the least that keeps it
working.

The server runs where the session's executor runs commands. Every path it's told, and every
path it answers with, goes through a PathMap, for a sandbox where the workspace has another
path than it has here. Docker and the jail keep the workspace's path, so for them, as for
the local executor, the map changes nothing.
"""

import asyncio
import contextlib
import json
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path, PurePath, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from zwans import __version__

REQUEST_TIMEOUT = 20.0  # seconds one request may take
SHUTDOWN_TIMEOUT = 2.0
SETTLE = 0.2  # seconds without a new publication before diagnostics count as final
METHOD_NOT_FOUND = -32601
MAX_MESSAGE_BYTES = 64 * 1024 * 1024

# What the client can do, as the server is told at the start.
CAPABILITIES: dict[str, Any] = {
    "textDocument": {
        "synchronization": {"dynamicRegistration": False, "didSave": True},
        "publishDiagnostics": {"relatedInformation": False, "versionSupport": True},
        "definition": {"linkSupport": True},
        "references": {},
        "hover": {"contentFormat": ["markdown", "plaintext"]},
        "documentSymbol": {"hierarchicalDocumentSymbolSupport": True},
        "rename": {"prepareSupport": True},
    },
    "workspace": {
        "configuration": True,
        # Not "workspaceFolders": pyright, told the client has them, starts but never looks
        # at a file (1.1.390). The folder still goes in the initialize request's params.
        "symbol": {},
        # A rename's edits come with each file's version, so stale ones can be refused. A
        # file may be renamed with them (rust-analyzer renames a module's file), but not
        # created or deleted.
        "workspaceEdit": {
            "documentChanges": True,
            "resourceOperations": ["rename"],
            "failureHandling": "abort",
        },
    },
    "window": {"workDoneProgress": False},
}


class LspError(Exception):
    """The server failed, stopped, or took too long."""


def uri_path(uri: str) -> Path:
    return Path(url2pathname(unquote(urlparse(uri).path)))


@dataclass(frozen=True)
class PathMap:
    """The workspace's path here (`host`) and where the server sees it (`inside`). Paths
    outside the workspace are the same on both sides. A sandbox's paths are POSIX ones,
    even when this machine's are Windows paths."""

    host: Path
    inside: PurePath

    def __post_init__(self) -> None:
        # "/sandbox/project" read as a Windows path has no drive, so isn't absolute there.
        if not self.inside.is_absolute():
            object.__setattr__(self, "inside", PurePosixPath(self.inside.as_posix()))

    @property
    def _foreign(self) -> bool:
        return type(self.inside) is PurePosixPath and not isinstance(self.host, PurePosixPath)

    def to_inside(self, path: Path) -> PurePath:
        if path.is_relative_to(self.host):
            return self.inside.joinpath(*path.relative_to(self.host).parts)
        return path

    def to_host(self, path: PurePath) -> Path:
        inner = PurePosixPath(path.as_posix()) if self._foreign else path
        if inner.is_relative_to(self.inside):
            return self.host.joinpath(*inner.relative_to(self.inside).parts)
        return Path(path)


class LspClient:
    """One running server. `start` it, then open documents and make requests; `close` stops
    it. `stop` stops the program it talks to, however it was started."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        root: Path,
        stop: Callable[[], Awaitable[None]],
        settings: dict[str, Any] | None = None,
        paths: PathMap | None = None,
    ) -> None:
        self.root = root
        self.paths = paths or PathMap(root, root)
        self._reader = reader
        self._writer = writer
        self._stop = stop
        self._settings = settings or {}  # answers to workspace/configuration, by section
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._write_lock = asyncio.Lock()
        self._published: dict[str, int] = {}  # how many times each document's were published
        self._changed = asyncio.Condition()
        self.diagnostics: dict[str, list[dict[str, Any]]] = {}  # by document URI
        self.capabilities: dict[str, Any] = {}
        self._versions: dict[str, int] = {}  # open documents
        self._texts: dict[str, str] = {}
        self._task: asyncio.Task[None] | None = None
        self.stopped: str | None = None  # why it stopped, once it has

    async def start(self, initialization: dict[str, Any] | None = None) -> None:
        self._task = asyncio.create_task(self._read_loop())
        root_uri = self.uri(self.root)
        params = {
            "processId": os.getpid(),
            "clientInfo": {"name": "zwans", "version": __version__},
            "rootUri": root_uri,
            "rootPath": str(self.paths.to_inside(self.root.resolve())),
            "workspaceFolders": [{"uri": root_uri, "name": self.root.name}],
            "capabilities": CAPABILITIES,
            "initializationOptions": initialization or {},
        }
        result = await self.request("initialize", params, timeout=60)
        if isinstance(result, dict):
            self.capabilities = result.get("capabilities") or {}
        await self.notify("initialized", {})

    # -- paths

    def uri(self, path: Path) -> str:
        """A file here, as the server knows it."""
        return self.paths.to_inside(path.resolve()).as_uri()

    def path(self, uri: str) -> Path:
        """A file the server names, as it is here."""
        return self.paths.to_host(uri_path(uri))

    # -- documents

    def is_open(self, path: Path) -> bool:
        return self.uri(path) in self._versions

    def open_paths(self) -> list[Path]:
        return [self.path(uri) for uri in self._versions]

    def version(self, path: Path) -> int | None:
        """The version the server has of an open file, as its edits name it."""
        return self._versions.get(self.uri(path))

    async def forget(self, path: Path) -> None:
        """Close a file that is gone, as after a rename moved it."""
        uri = self.uri(path)
        if self._versions.pop(uri, None) is not None:
            self._texts.pop(uri, None)
            await self.notify("textDocument/didClose", {"textDocument": {"uri": uri}})

    def text(self, path: Path) -> str | None:
        """The text the server has for an open file."""
        return self._texts.get(self.uri(path))

    def published(self, path: Path) -> int:
        """How many times diagnostics for the file have come in: pass to `wait_diagnostics`."""
        return self._published.get(self.uri(path), 0)

    async def sync(self, path: Path, text: str, language_id: str) -> bool:
        """Open the file, or tell the server its new text. Returns False when the server
        already has this exact text, so no new diagnostics will come."""
        uri = self.uri(path)
        version = self._versions.get(uri)
        if version is None:
            self._versions[uri] = 1
            self._texts[uri] = text
            document = {"uri": uri, "languageId": language_id, "version": 1, "text": text}
            await self.notify("textDocument/didOpen", {"textDocument": document})
            return True
        if self._texts.get(uri) == text:
            return False
        self._versions[uri] = version + 1
        self._texts[uri] = text
        await self.notify(
            "textDocument/didChange",
            {
                "textDocument": {"uri": uri, "version": version + 1},
                "contentChanges": [{"text": text}],
            },
        )
        await self.notify("textDocument/didSave", {"textDocument": {"uri": uri}, "text": text})
        return True

    async def wait_diagnostics(self, path: Path, seen: int, timeout: float) -> bool:
        """Wait for diagnostics newer than `seen` publications, then for the server to stop
        sending more (pyright, for one, publishes twice: syntax first, then types). Returns
        whether any came in time."""
        uri = self.uri(path)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        async with self._changed:
            while self._published.get(uri, 0) <= seen:
                left = deadline - loop.time()
                if left <= 0 or self.stopped:
                    return False
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._changed.wait(), left)
            while True:
                count = self._published.get(uri, 0)
                left = min(SETTLE, deadline - loop.time())
                if left <= 0:
                    return True
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._changed.wait(), left)
                if self._published.get(uri, 0) == count:
                    return True

    def diagnostics_for(self, path: Path) -> list[dict[str, Any]]:
        return self.diagnostics.get(self.uri(path), [])

    # -- messages

    async def request(self, method: str, params: Any, timeout: float = REQUEST_TIMEOUT) -> Any:
        if self.stopped:
            raise LspError(self.stopped)
        self._next_id += 1
        request_id = self._next_id
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            await self._send(
                {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
            )
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            with contextlib.suppress(LspError, OSError):
                await self.notify("$/cancelRequest", {"id": request_id})
            raise LspError(
                f"The language server took over {timeout:g}s to answer {method}."
            ) from None
        finally:
            self._pending.pop(request_id, None)

    async def notify(self, method: str, params: Any) -> None:
        await self._send({"jsonrpc": "2.0", "method": method, "params": params})

    async def _send(self, message: dict[str, Any]) -> None:
        if self.stopped:
            raise LspError(self.stopped)
        body = json.dumps(message, ensure_ascii=False).encode("utf-8")
        async with self._write_lock:
            try:
                self._writer.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body)
                await self._writer.drain()
            except (BrokenPipeError, ConnectionResetError) as exc:
                self._ended("The language server stopped.")
                raise LspError("The language server stopped.") from exc

    async def _read_loop(self) -> None:
        try:
            while True:
                message = await read_message(self._reader)
                if message is None:
                    break
                await self._handle(message)
        except (OSError, ValueError, asyncio.IncompleteReadError):
            pass
        self._ended("The language server stopped.")

    def _ended(self, why: str) -> None:
        if self.stopped is None:
            self.stopped = why
        for future in self._pending.values():
            if not future.done():
                future.set_exception(LspError(why))
        # Wake anyone waiting for diagnostics, so they see it has stopped.
        asyncio.get_running_loop().create_task(self._wake())

    async def _wake(self) -> None:
        async with self._changed:
            self._changed.notify_all()

    async def _handle(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        if method is None:  # a response to one of ours
            future = self._pending.get(message.get("id", -1))
            if future is not None and not future.done():
                if "error" in message:
                    error = message["error"] or {}
                    future.set_exception(LspError(str(error.get("message", "request failed"))))
                else:
                    future.set_result(message.get("result"))
            return
        if "id" in message:  # a request of the server's
            await self._answer(message["id"], method, message.get("params"))
            return
        if method == "textDocument/publishDiagnostics":
            params = message.get("params") or {}
            uri = params.get("uri")
            if isinstance(uri, str):
                self.diagnostics[uri] = list(params.get("diagnostics") or [])
                async with self._changed:
                    self._published[uri] = self._published.get(uri, 0) + 1
                    self._changed.notify_all()

    async def _answer(self, request_id: Any, method: str, params: Any) -> None:
        result: Any = None
        if method == "workspace/configuration":
            items = (params or {}).get("items") or []
            result = [self._settings.get(item.get("section", ""), None) for item in items]
        elif method == "workspace/workspaceFolders":
            result = [{"uri": self.uri(self.root), "name": self.root.name}]
        elif method not in (
            "client/registerCapability",
            "client/unregisterCapability",
            "window/workDoneProgress/create",
            "window/showMessageRequest",
            "workspace/diagnostic/refresh",
            "workspace/semanticTokens/refresh",
            "workspace/inlayHint/refresh",
            "workspace/codeLens/refresh",
        ):
            error = {"code": METHOD_NOT_FOUND, "message": f"Zwans doesn't handle {method}"}
            await self._send({"jsonrpc": "2.0", "id": request_id, "error": error})
            return
        await self._send({"jsonrpc": "2.0", "id": request_id, "result": result})

    async def close(self) -> None:
        """Ask the server to shut down, then stop it whether or not it did."""
        if self.stopped is None:
            with contextlib.suppress(LspError, OSError):
                await self.request("shutdown", None, timeout=SHUTDOWN_TIMEOUT)
                await self.notify("exit", None)
        self.stopped = self.stopped or "The language server was stopped."
        with contextlib.suppress(OSError):
            await self._stop()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task


async def read_message(reader: asyncio.StreamReader) -> dict[str, Any] | None:
    """The next message, or None at the end of the stream. Lines that aren't headers, such
    as a server's stray log output, are skipped."""
    length: int | None = None
    while True:
        line = await reader.readline()
        if not line:
            return None
        text = line.decode("ascii", "replace").strip()
        if not text:
            if length is not None:
                break
            continue
        name, colon, value = text.partition(":")
        if colon and name.strip().lower() == "content-length":
            with contextlib.suppress(ValueError):
                length = int(value.strip())
    if length < 0 or length > MAX_MESSAGE_BYTES:
        raise ValueError(f"A language server message of {length} bytes")
    body = await reader.readexactly(length)
    message = json.loads(body.decode("utf-8", "replace"))
    return message if isinstance(message, dict) else {}


def utf16_column(line: str, index: int) -> int:
    """A position in a line, counted as LSP counts it: in UTF-16 code units."""
    return len(line[:index].encode("utf-16-le")) // 2


def from_utf16(line: str, units: int) -> int:
    """The index in `line` of a position counted in UTF-16 code units."""
    count = 0
    for index, char in enumerate(line):
        if count >= units:
            return index
        count += 2 if ord(char) > 0xFFFF else 1
    return len(line)
