"""Which files a shell command changed, so the language servers can check them as they check
an Edit's. A command says nothing about the files it writes, so the workspace's source files
are stamped (time and size) before it runs and compared after."""

import os
from collections.abc import Collection
from pathlib import Path

# Folders never looked in: dependencies, caches and build output, besides any whose name
# starts with a dot (.git, .venv, .zwans...).
SKIP_FOLDERS = frozenset({"node_modules", "__pycache__", "venv", "env", "target", "dist", "build"})
MAX_FILES = 10_000  # more source files than this (about 0.2 s to stamp), and it isn't watched

Stamps = dict[str, tuple[int, int]]  # path relative to the workspace -> (mtime in ns, size)


def stamp(root: Path, suffixes: Collection[str], limit: int = MAX_FILES) -> Stamps | None:
    """The time and size of every file under `root` with one of these suffixes (lower case,
    with the dot). None when there are more than `limit` of them."""
    found: Stamps = {}
    folders = [root]
    while folders:
        folder = folders.pop()
        try:
            with os.scandir(folder) as entries:
                listed = list(entries)
        except OSError:
            continue  # gone, or not ours to read
        for entry in listed:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if not entry.name.startswith(".") and entry.name not in SKIP_FOLDERS:
                        folders.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    if os.path.splitext(entry.name)[1].lower() not in suffixes:
                        continue
                    info = entry.stat(follow_symlinks=False)
                    relative = Path(os.path.relpath(entry.path, root)).as_posix()
                    found[relative] = (info.st_mtime_ns, info.st_size)
                    if len(found) > limit:
                        return None
            except OSError:
                continue
    return found


def changed(before: Stamps, after: Stamps) -> list[str]:
    """The files that are new or different, in path order. Deleted ones are left out: there's
    nothing left to check."""
    return sorted(path for path, mark in after.items() if before.get(path) != mark)


MAX_CACHED_BYTES = 20_000_000  # source text kept to compare against; more, and none is kept


class SourceCache:
    """The text of the workspace's source files as they were before a command ran, so the
    errors a file already had can be told from the ones the command brought. Each refresh
    reads only the files whose stamp changed since the last one."""

    def __init__(self, root: Path, limit: int = MAX_CACHED_BYTES) -> None:
        self.root = root
        self.limit = limit
        self.enabled = True  # off once the sources turn out to be more than `limit` bytes
        self._entries: dict[str, tuple[tuple[int, int], str]] = {}

    def refresh(self, stamps: Stamps) -> None:
        """Bring the cache up to these stamps: read what's new or changed, drop what's gone."""
        if not self.enabled:
            return
        for path in [path for path in self._entries if path not in stamps]:
            del self._entries[path]
        size = sum(len(text) for _, text in self._entries.values())
        for path, mark in stamps.items():
            held = self._entries.get(path)
            if held is not None and held[0] == mark:
                continue
            try:
                text = (self.root / path).read_bytes().decode("utf-8", "replace")
            except OSError:
                self._entries.pop(path, None)
                continue
            size += len(text) - (len(held[1]) if held else 0)
            if size > self.limit:
                self.enabled = False
                self._entries.clear()
                return
            self._entries[path] = (mark, text)

    def text(self, path: str) -> str | None:
        """The file's text at the last refresh, if it was cached."""
        held = self._entries.get(path)
        return held[1] if held else None
