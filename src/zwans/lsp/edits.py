"""A WorkspaceEdit, as a language server's rename returns it, turned into the files it changes.

Nothing is written here. `plan` reads each file through the executor and makes the edits in
memory, so the caller can show the diff, have the policy judge each file, and write them all
through the same executor as Edit does. The whole edit is refused when any part of it can't
be made as the server meant it: a file outside the workspace, edits made against a version
of a file the server no longer has, edits that overlap, or a file created or deleted. A file
renamed (rust-analyzer renames a module's file with the module) is kept when it is simple:
both paths in the workspace and nothing at the new one yet.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zwans.executor.local import LocalExecutor, OutsideWorkspaceError
from zwans.lsp.client import LspClient, from_utf16
from zwans.tools.text import TextFile


class EditRefused(Exception):
    """Why a WorkspaceEdit can't be made. Nothing has been written."""


@dataclass
class FileChange:
    path: str  # relative to the workspace, as the file is now
    data: bytes  # its contents when the edit was planned, to tell whether it changed since
    file: TextFile
    text: str  # with the edits made
    edits: int = 0  # text edits in it
    moved_to: str | None = None  # where a rename of the file moves it

    @property
    def target(self) -> str:
        return self.moved_to or self.path


async def plan(edit: Any, client: LspClient, executor: LocalExecutor) -> list[FileChange]:
    """Each file the edit changes, in the order the server first named them. Raises
    EditRefused."""
    if not isinstance(edit, dict):
        raise EditRefused("The server's answer isn't a workspace edit.")
    changes: dict[str, FileChange] = {}  # by where each file will be

    async def file(path: str) -> FileChange:
        if path not in changes:
            try:
                data = await executor.read_bytes(path)
            except OSError as exc:
                raise EditRefused(f"{path} can't be read: {exc.strerror or exc}") from exc
            text = TextFile.decode(data)
            changes[path] = FileChange(path, data, text, text.text)
        return changes[path]

    for step in _steps(edit):
        kind = step.get("kind")
        if kind == "rename":
            old = _inside(client, step.get("oldUri"), executor)
            new = _inside(client, step.get("newUri"), executor)
            change = await file(old)
            if new in changes or executor.resolve(new).exists():
                raise EditRefused(
                    f"The server would move {old} to {new}, which already exists, so nothing "
                    "was changed."
                )
            del changes[old]
            change.moved_to = new
            changes[new] = change
        elif kind is not None:
            raise EditRefused(
                f"The server would {kind} a file ({_uri_text(step)}), which Zwans doesn't do "
                "as part of a rename, so nothing was changed."
            )
        else:
            document = step.get("textDocument") or {}
            path = _inside(client, document.get("uri"), executor)
            version = document.get("version")
            have = client.version(executor.root / path)
            if version is not None and have is not None and version != have:
                raise EditRefused(
                    f"The server's edits for {path} are for version {version} of it, but it has "
                    f"version {have} now, so nothing was changed. Try again."
                )
            edits = [e for e in step.get("edits") or [] if isinstance(e, dict)]
            change = await file(path)
            try:
                change.text = apply_edits(change.text, edits)
            except ValueError as exc:
                raise EditRefused(f"The server's edits for {path} {exc}.") from exc
            change.edits += len(edits)
    return [change for change in changes.values() if change.moved_to or change.edits]


def _steps(edit: dict[str, Any]) -> list[dict[str, Any]]:
    """The edit's parts in order: documentChanges when the server sent them, which carry
    versions and file operations, else the plain map of changes by file."""
    document_changes = edit.get("documentChanges")
    if isinstance(document_changes, list):
        return [step for step in document_changes if isinstance(step, dict)]
    changes = edit.get("changes")
    if isinstance(changes, dict):
        return [
            {"textDocument": {"uri": uri, "version": None}, "edits": edits}
            for uri, edits in changes.items()
            if isinstance(edits, list)
        ]
    return []


def _inside(client: LspClient, uri: Any, executor: LocalExecutor) -> str:
    """A file the server names, relative to the workspace. Raises EditRefused outside it."""
    if not isinstance(uri, str) or not uri.startswith("file:"):
        raise EditRefused(f"The server named a file Zwans can't edit ({uri}), so nothing changed.")
    path: Path = client.path(uri)
    try:
        return executor.relative(str(path))
    except OutsideWorkspaceError:
        raise EditRefused(
            f"The server would also edit {path}, which is outside the workspace, so nothing "
            "was changed."
        ) from None


def _uri_text(step: dict[str, Any]) -> str:
    return str(step.get("uri") or step.get("oldUri") or "")


def apply_edits(text: str, edits: list[dict[str, Any]]) -> str:
    """The text with LSP TextEdits made: ranges in lines and UTF-16 columns, all against the
    text as it was. Raises ValueError for edits that overlap or fall outside the text."""
    lines = text.split("\n")
    starts = [0]
    for line in lines[:-1]:
        starts.append(starts[-1] + len(line) + 1)

    def offset(position: Any) -> int:
        if not isinstance(position, dict):
            raise ValueError("have a range that isn't one")
        line, units = int(position.get("line", -1)), int(position.get("character", 0))
        if line < 0:
            raise ValueError("start before the file does")
        if line >= len(lines):
            return len(text)  # past the end means the end
        return starts[line] + from_utf16(lines[line], units)

    spans = []
    for edit in edits:
        where = edit.get("range") or {}
        start, end = offset(where.get("start")), offset(where.get("end"))
        if end < start:
            raise ValueError("have a range that ends before it starts")
        spans.append((start, end, str(edit.get("newText", "")).replace("\r\n", "\n")))
    spans.sort(key=lambda span: (span[0], span[1]))  # stable: inserts keep their order
    pieces: list[str] = []
    done = 0
    for start, end, new in spans:
        if start < done:
            raise ValueError("overlap")
        pieces += [text[done:start], new]
        done = end
    pieces.append(text[done:])
    return "".join(pieces)
