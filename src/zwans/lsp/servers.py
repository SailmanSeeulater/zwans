"""Which language servers Zwans knows, and the session's running ones.

Each file type gets the first server on the list that is installed: the ones the config
adds come first, then the built-in ones. A server starts the first time it's needed, once
the policy has allowed its command, and keeps running until the session closes.

The built-in servers are set up not to run the project's own code where they'd otherwise
do it: rust-analyzer without build scripts, proc macros or `cargo check` on save,
typescript-language-server with the tsserver installed beside it rather than the project's
`node_modules`, and without downloading type packages, gopls without downloading a Go
toolchain or modules. A config entry with its own `initialization` can turn these back on.

Servers are looked for where the executor runs commands: on this machine's PATH, which the
jail shares, or, for Docker, in the container, asked once when the session starts (`locate`).
"""

import asyncio
import contextlib
import os
import re
import shlex
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from zwans.executor.local import LocalExecutor, find_program
from zwans.lsp.client import LspClient, LspError, PathMap, from_utf16
from zwans.lsp.watch import SourceCache

if TYPE_CHECKING:
    from zwans.config import LspServerConfig

FIRST_WAIT = 15.0  # seconds to wait for a file's first diagnostics: a server may be starting
WAIT = 5.0  # seconds to wait for them after a later edit
MAX_SHOWN = 10  # errors listed per file
MAX_MESSAGE_CHARS = 300


@dataclass(frozen=True)
class ServerSpec:
    name: str  # "pyright"
    language: str  # "Python", for people and the model
    extensions: tuple[str, ...]
    command: tuple[str, ...]
    program: str = ""  # what must be installed, when the command starts with `env`
    roots: tuple[str, ...] = ()  # files that mark a project's folder, nearest first
    initialization: Mapping[str, Any] = field(default_factory=dict)
    settings: Mapping[str, Any] = field(default_factory=dict)  # workspace/configuration
    language_ids: Mapping[str, str] = field(default_factory=dict)  # by extension

    @property
    def command_text(self) -> str:
        """The command as the policy judges it and the question shows it."""
        return shlex.join(self.command)

    @property
    def needs(self) -> str:
        return self.program or self.command[0]

    def language_id(self, path: Path) -> str:
        suffix = path.suffix.lower()
        return self.language_ids.get(suffix, self.language.lower())


PYTHON = (".py", ".pyi")
PYTHON_ROOTS = ("pyproject.toml", "setup.py", "setup.cfg", "pyrightconfig.json")
SCRIPT_IDS = {
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "typescriptreact",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascriptreact",
}
C_IDS = {".c": "c", ".h": "c"}

BUILT_IN: tuple[ServerSpec, ...] = (
    ServerSpec(
        "basedpyright",
        "Python",
        PYTHON,
        ("basedpyright-langserver", "--stdio"),
        roots=PYTHON_ROOTS,
    ),
    ServerSpec("pyright", "Python", PYTHON, ("pyright-langserver", "--stdio"), roots=PYTHON_ROOTS),
    # Lint only: undefined names, unused imports and the like, when no pyright is installed.
    ServerSpec("ruff", "Python", PYTHON, ("ruff", "server"), roots=PYTHON_ROOTS),
    ServerSpec(
        "typescript",
        "TypeScript and JavaScript",
        tuple(SCRIPT_IDS),
        ("typescript-language-server", "--stdio"),
        roots=("tsconfig.json", "jsconfig.json", "package.json"),
        initialization={"disableAutomaticTypingAcquisition": True},
        language_ids=SCRIPT_IDS,
    ),
    ServerSpec(
        "gopls",
        "Go",
        (".go",),
        ("env", "GOTOOLCHAIN=local", "GOPROXY=off", "gopls"),
        program="gopls",
        roots=("go.work", "go.mod"),
    ),
    ServerSpec(
        "rust-analyzer",
        "Rust",
        (".rs",),
        ("rust-analyzer",),
        roots=("Cargo.toml",),
        initialization={
            "cargo": {"buildScripts": {"enable": False}},
            "procMacro": {"enable": False},
            "checkOnSave": False,
        },
    ),
    ServerSpec(
        "clangd",
        "C and C++",
        (".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh"),
        ("clangd",),
        roots=("compile_commands.json", "CMakeLists.txt", ".clangd"),
        language_ids={**C_IDS, ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp"},
    ),
)


def server_specs(configured: Mapping[str, "LspServerConfig"]) -> list[ServerSpec]:
    """The servers to choose from, in order: the config's own first, then the built-in ones
    it doesn't turn off. A config entry named like a built-in one changes it."""
    built_in = {spec.name: spec for spec in BUILT_IN}
    specs: list[ServerSpec] = []
    for name, entry in configured.items():
        if entry.disabled:
            continue
        base = built_in.get(name)
        command = tuple(entry.command) or (base.command if base else ())
        extensions = tuple(e if e.startswith(".") else f".{e}" for e in entry.extensions)
        extensions = extensions or (base.extensions if base else ())
        if not command or not extensions:
            continue  # the config's own check says so (config.py)
        specs.append(
            ServerSpec(
                name=name,
                language=base.language if base else name,
                extensions=tuple(e.lower() for e in extensions),
                command=command,
                program="" if entry.command else (base.program if base else ""),
                roots=tuple(entry.roots) or (base.roots if base else ()),
                initialization=entry.initialization or (base.initialization if base else {}),
                settings=entry.settings,
                language_ids=base.language_ids if base else {},
            )
        )
    specs += [spec for spec in BUILT_IN if spec.name not in configured]
    return specs


def installed(program: str) -> str | None:
    """Where a program is, or None. A path is taken as it is."""
    try:
        return find_program(program)
    except FileNotFoundError:
        return None


def tsserver_beside(real: str) -> str | None:
    """Where the tsserver installed beside typescript-language-server would be, from the real
    file behind its command, so a project's own `node_modules/typescript` isn't what runs."""
    here = (PurePosixPath(real) if real.startswith("/") else Path(real)).parent
    for folder in (here, *here.parents):
        if folder.name == "node_modules":
            return str(folder / "typescript" / "lib" / "tsserver.js")
    return None


@dataclass
class _Running:
    client: LspClient
    spec: ServerSpec


class LanguageServers:
    """The session's language servers, started as they're needed. `approve` a server (once the
    policy has allowed its command) before it's started for a file."""

    def __init__(self, root: Path, specs: Sequence[ServerSpec], *, on_host: bool = True) -> None:
        self.root = root.resolve()
        self.specs = list(specs)
        # Whether programs are looked for on this machine; if not, only `locate` finds them.
        self.on_host = on_host
        self._where: dict[str, str | None] = {}  # program -> its path, once looked up
        self._real: dict[str, str] = {}  # program -> the real file behind it, from `locate`
        self._approved: set[str] = set()
        self._refused: set[str] = set()
        self.failed: dict[str, str] = {}  # server name -> why it couldn't start
        self._running: dict[tuple[str, Path], _Running] = {}
        self._starting: dict[tuple[str, Path], asyncio.Lock] = {}
        # Whether shell commands' changes are looked for (see lsp/watch.py): off once the
        # workspace turns out to have too many files to stamp before every command.
        self.watching = True
        self.sources = SourceCache(self.root)  # files' text before a command, to compare with

    # -- which server

    def spec_for(self, path: str | Path) -> ServerSpec | None:
        suffix = Path(path).suffix.lower()
        if not suffix:
            return None
        for spec in self.specs:
            if suffix in spec.extensions and self._found(spec.needs) is not None:
                return spec
        return None

    def suffixes(self) -> frozenset[str]:
        """The file suffixes a server could still check: those of installed servers that
        haven't been refused or failed to start."""
        return frozenset(
            suffix
            for spec in self.specs
            if spec.name not in self._refused
            and spec.name not in self.failed
            and self._found(spec.needs) is not None
            for suffix in spec.extensions
        )

    def _found(self, program: str) -> str | None:
        if program not in self._where:
            if not self.on_host:
                return None  # not located in the sandbox (yet)
            self._where[program] = installed(program)
        return self._where[program]

    async def locate(self, executor: LocalExecutor) -> None:
        """Look for every server's program where the executor runs commands, all at once:
        for Docker, one `docker exec` when the session starts. One that can't be asked
        finds none."""
        wanted = (name for spec in self.specs for name in (spec.needs, spec.command[0]))
        names = list(dict.fromkeys(wanted))
        try:
            found = await executor.find_programs(names)
        except Exception:  # a container that can't be asked has no servers to offer
            found = {}
        for name in names:
            path, real = found.get(name, (None, None))
            self._where[name] = path
            if real:
                self._real[name] = real

    def root_for(self, spec: ServerSpec, file: Path) -> Path:
        """The nearest folder above the file, inside the workspace, that holds one of the
        server's marker files; the workspace when none does."""
        for folder in file.parents:
            if not folder.is_relative_to(self.root):
                break
            if any((folder / marker).exists() for marker in spec.roots):
                return folder
        return self.root

    def to_approve(self, paths: Sequence[str]) -> list[ServerSpec]:
        """The servers these files need that the policy hasn't judged yet."""
        wanted: dict[str, ServerSpec] = {}
        for path in paths:
            spec = self.spec_for(path)
            if spec is None:
                continue
            if spec.name in self._approved or spec.name in self._refused:
                continue
            if spec.name in self.failed:
                continue
            wanted[spec.name] = spec
        return list(wanted.values())

    def approve(self, spec: ServerSpec) -> None:
        self._approved.add(spec.name)
        self._refused.discard(spec.name)

    def refuse(self, spec: ServerSpec) -> None:
        """The policy or the person said no: don't start it or ask again this session."""
        self._refused.add(spec.name)

    def approved(self, spec: ServerSpec) -> bool:
        return spec.name in self._approved

    def refused(self, spec: ServerSpec) -> bool:
        return spec.name in self._refused

    def is_running(self, spec: ServerSpec, file: Path) -> bool:
        running = self._running.get((spec.name, self.root_for(spec, file)))
        return running is not None and running.client.stopped is None

    # -- running

    async def client(self, spec: ServerSpec, file: Path, executor: LocalExecutor) -> LspClient:
        """The running server for this file, started if it isn't yet. Raises LspError."""
        if spec.name in self.failed:
            raise LspError(self.failed[spec.name])
        key = (spec.name, self.root_for(spec, file))
        lock = self._starting.setdefault(key, asyncio.Lock())
        async with lock:
            running = self._running.get(key)
            if running is not None and running.client.stopped is None:
                return running.client
            try:
                client = await self._start(spec, key[1], executor)
            except (LspError, OSError) as exc:
                self.failed[spec.name] = f"{spec.name} couldn't start: {exc}"
                raise LspError(self.failed[spec.name]) from exc
            self._running[key] = _Running(client, spec)
            return client

    async def _start(self, spec: ServerSpec, root: Path, executor: LocalExecutor) -> LspClient:
        found = self._found(spec.command[0])
        if found is None:
            raise LspError(f"{spec.command[0]} isn't installed")
        argv = [found, *spec.command[1:]]
        executor.reveal(found)  # the jail shows only what's on PATH, unless told
        initialization = dict(spec.initialization)
        if spec.name == "typescript" and "tsserver" not in initialization:
            tsserver = await self._tsserver(spec, executor)
            if tsserver is not None:
                initialization["tsserver"] = {"path": tsserver}
        paths = PathMap(executor.root, executor.command_root)
        # The server's own log output goes nowhere: it would run into the messages.
        inside = paths.to_inside(root)
        cd = f"cd {shlex.quote(str(inside))} && " if root != executor.root else ""
        command = f"{cd}exec {shlex.join(argv)} 2>/dev/null"
        process = await executor.start_process(executor.shell_argv(command), stdin=True)
        assert process.stdin is not None and process.stdout is not None

        async def stop() -> None:
            await executor.stop_process(process)

        settings = dict(spec.settings)
        client = LspClient(process.stdout, process.stdin, root, stop, settings, paths)
        try:
            await client.start(initialization)
        except BaseException:
            await client.close()
            raise
        return client

    async def _tsserver(self, spec: ServerSpec, executor: LocalExecutor) -> str | None:
        """The tsserver beside typescript-language-server, where the server will run."""
        program = self._found(spec.needs)
        if program is None:
            return None
        real = self._real.get(spec.needs) or os.path.realpath(program)
        tsserver = tsserver_beside(real)
        if tsserver is None:
            return None
        if self.on_host:
            return tsserver if Path(tsserver).is_file() else None
        result = await executor.run(["test", "-f", tsserver], timeout=10)
        return tsserver if result.exit_code == 0 else None

    async def errors(
        self, path: str, executor: LocalExecutor, *, wait: bool = True
    ) -> tuple[ServerSpec, list[dict[str, Any]], str] | None:
        """The errors a file has now, with its server and text: None when no approved server
        covers it. Raises LspError."""
        spec = self.spec_for(path)
        if spec is None or not self.approved(spec):
            return None
        relative = executor.relative(path)
        file = self.root / relative
        client = await self.client(spec, file, executor)
        text = (await executor.read_bytes(relative)).decode("utf-8", "replace")
        first = not client.is_open(file)
        seen = client.published(file)
        if await client.sync(file, text, spec.language_id(file)) and wait:
            await client.wait_diagnostics(file, seen, FIRST_WAIT if first else WAIT)
        return spec, _errors_only(client.diagnostics_for(file)), text

    async def check(
        self,
        paths: Sequence[str],
        diff: str | None,
        executor: LocalExecutor,
        before: Mapping[str, str] | None = None,
    ) -> str:
        """What the servers now report for files an edit or command changed, for the model:
        the errors on the lines it changed first. Errors a file already had are left out when
        its text from before is known: the server's, if it had the file open, else `before`'s
        (text by path relative to the workspace). Empty when there's nothing new to say."""
        changed = changed_lines(diff) if diff else {}
        notes: list[str] = []
        for path in dict.fromkeys(paths):
            try:
                had = await self._errors_before(path, executor, before or {})
                found = await self.errors(path, executor)
            except (LspError, OSError, ValueError):
                continue  # a server that failed says so once, when it's started
            if found is None:
                continue
            spec, errors, text = found
            kept = 0
            if had is not None:
                errors, kept = new_errors(errors, text, *had)
            if errors:
                relative = executor.relative(path)
                note = describe(spec, relative, errors, text, changed.get(relative))
                if kept:
                    plural = "s" if kept != 1 else ""
                    note += f"\nNot shown: {kept} error{plural} the file already had."
                notes.append(note)
        return "\n\n".join(notes)

    async def _errors_before(
        self, path: str, executor: LocalExecutor, before: Mapping[str, str]
    ) -> tuple[list[dict[str, Any]], str] | None:
        """The errors a file had before the change, with its text then: what the server last
        said about it, or what it says about its text in `before`. None when neither is known
        (a new file, or one not read in time), so all its errors count as new."""
        spec = self.spec_for(path)
        if spec is None or not self.approved(spec):
            return None
        relative = executor.relative(path)
        file = self.root / relative
        client = await self.client(spec, file, executor)
        if client.is_open(file):
            text = client.text(file)
            if text is None:
                return None
            return _errors_only(client.diagnostics_for(file)), text
        text = before.get(relative)
        if text is None:
            return None
        seen = client.published(file)
        if await client.sync(file, text, spec.language_id(file)):
            await client.wait_diagnostics(file, seen, FIRST_WAIT)
        return _errors_only(client.diagnostics_for(file)), text

    async def aclose(self) -> None:
        running, self._running = list(self._running.values()), {}
        for each in running:
            with contextlib.suppress(Exception):
                await each.client.close()


def describe(
    spec: ServerSpec,
    path: str,
    errors: Sequence[dict[str, Any]],
    text: str,
    changed: set[int] | None,
) -> str:
    """A file's errors as the model reads them: line:column, the message, and its code."""
    lines = text.split("\n")
    entries: list[tuple[int, str]] = []
    for error in sorted(errors, key=_line_of):
        line = _line_of(error)
        start = (error.get("range") or {}).get("start") or {}
        units = int(start.get("character", 0) or 0)
        column = from_utf16(lines[line], units) + 1 if line < len(lines) else units + 1
        message = " ".join(str(error.get("message", "")).split())[:MAX_MESSAGE_CHARS]
        code = error.get("code")
        if isinstance(code, dict):
            code = code.get("value")
        suffix = f" [{code}]" if code not in (None, "") else ""
        entries.append((line + 1, f"  {line + 1}:{column} {message}{suffix}"))
    count = f"{len(entries)} error{'s' if len(entries) != 1 else ''}"
    head = f"{spec.name} now reports {count} in {path}:"
    if changed is None:
        return "\n".join([head, *_capped([entry for _, entry in entries])])
    near = [entry for number, entry in entries if number in changed]
    rest = [entry for number, entry in entries if number not in changed]
    parts = [head]
    if near:
        parts += ["On lines this edit changed:", *_capped(near)]
    if rest:
        label = (
            "Elsewhere in the file:" if near else "None on the lines this edit changed; elsewhere:"
        )
        parts += [label, *_capped(rest, MAX_SHOWN - min(len(near), MAX_SHOWN))]
    return "\n".join(parts)


def _capped(entries: list[str], limit: int = MAX_SHOWN) -> list[str]:
    limit = max(limit, 1)
    if len(entries) <= limit:
        return entries
    return [*entries[:limit], f"  ... and {len(entries) - limit} more"]


def _line_of(error: dict[str, Any]) -> int:
    start = (error.get("range") or {}).get("start") or {}
    return int(start.get("line", 0) or 0)


def _errors_only(diagnostics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [d for d in diagnostics if d.get("severity", 1) == 1]


def _error_key(error: dict[str, Any], lines: Sequence[str]) -> tuple[str, str, str]:
    """What makes two errors the same one across an edit: its code, its message, and the text
    of its line, not the line's number, which moves when lines are added above it."""
    line = _line_of(error)
    text = lines[line].strip() if line < len(lines) else ""
    message = " ".join(str(error.get("message", "")).split())
    return str(error.get("code", "")), message, text


def new_errors(
    errors: list[dict[str, Any]], text: str, old: list[dict[str, Any]], old_text: str
) -> tuple[list[dict[str, Any]], int]:
    """The errors that weren't there before, and how many of `errors` were."""
    left = Counter(_error_key(error, old_text.split("\n")) for error in old)
    lines = text.split("\n")
    fresh: list[dict[str, Any]] = []
    for error in errors:
        key = _error_key(error, lines)
        if left[key]:
            left[key] -= 1
        else:
            fresh.append(error)
    return fresh, len(errors) - len(fresh)


HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def changed_lines(diff: str) -> dict[str, set[int]]:
    """The lines (1-based, in the new text) each file's diff adds or changes, by path. A line
    removed counts against the line now in its place, so an error where code was deleted is
    still near the change."""
    found: dict[str, set[int]] = {}
    lines: set[int] | None = None
    number = 0
    for row in diff.splitlines():
        if row.startswith("+++ "):
            name = row[4:].strip()
            name = name[2:] if name.startswith("b/") else name
            lines = found.setdefault(name, set())
            continue
        if row.startswith("--- "):
            continue
        hunk = HUNK.match(row)
        if hunk:
            number = int(hunk.group(1))
            continue
        if lines is None or not row:
            continue
        if row[0] == "+":
            lines.add(number)
            number += 1
        elif row[0] == "-":
            lines.add(max(number, 1))
        elif row[0] == " ":
            number += 1
    return found
