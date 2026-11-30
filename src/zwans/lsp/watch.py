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
