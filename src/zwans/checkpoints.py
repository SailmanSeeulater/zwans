"""Checkpoints: the workspace's files as they were around each turn, so a turn can be undone.

As every turn starts and ends, Zwans snapshots the workspace into a git repository of its own,
in ~/.zwans/checkpoints/<workspace>/, never the project's .git. It works in folders that aren't
git repositories, and it never touches the project's branches, index or history. Each
session keeps its snapshots on its own ref, one commit each, whose subject says what came
next (see AFTER). So what a turn changed is told apart from what changed between turns, which
is the person's (ownership.py), and an undo leaves the person's files alone.

Sessions from before turns' ends were recorded, and turns that were killed, have no snapshot
of the end: all that changed until the next one counts as that turn's.

A snapshot holds what git would: files the project's .gitignore leaves out, and a few
folders such as node_modules, aren't in it, so undoing a turn can't bring those back.
Neither can it undo what a command did outside the workspace, such as installing a package
or pushing to a server.
"""

import asyncio
import hashlib
import os
import re
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from zwans.ownership import Kind, Ledger, State

SNAPSHOT_TIMEOUT = 60.0  # seconds; a workspace too big to snapshot in that turns checkpoints off
# Left out even without a .gitignore saying so: big, and rebuilt by the project's tools.
EXCLUDED = ["node_modules/", ".venv/", "venv/", "__pycache__/", ".next/", ".DS_Store"]
AUTHOR = {
    # Set only for the snapshot commits, through the environment; the user's git config
    # isn't read for them or changed.
    "GIT_AUTHOR_NAME": "Zwans",
    "GIT_AUTHOR_EMAIL": "checkpoints@zwans.invalid",
    "GIT_COMMITTER_NAME": "Zwans",
    "GIT_COMMITTER_EMAIL": "checkpoints@zwans.invalid",
}
# What the changes after a snapshot are, by the first word of its subject. "rewound" and
# "redone" are what earlier versions wrote before putting files back.
AFTER: dict[str, Kind] = {
    "turn": "agent",
    "again": "agent",  # a turn that goes on, or a subagent working outside one
    "after": "you",
    "undo": "undo",
    "rewound": "undo",
    "undone": "you",
    "redo": "redo",
    "redone": "redo",
    "redid": "you",
}
LOCKED = "index.lock"  # git's complaint when another snapshot is being taken
LOCK_WAITS = 100  # times to try again, LOCK_WAIT apart
LOCK_WAIT = 0.05


class CheckpointError(Exception):
    pass


class YoursError(CheckpointError):
    """Going back would take changes the person made; `paths` are the files."""

    def __init__(self, paths: list[str], turn: int) -> None:
        one = len(paths) == 1
        super().__init__(
            f"{listed(paths)} {'has' if one else 'have'} changed since the agent's edits, "
            f"outside its turns, so undoing turn {turn} would take those changes too."
        )
        self.paths = paths


@dataclass(frozen=True)
class Change:
    status: str  # "added", "changed" or "deleted"
    path: str  # relative to the workspace


@dataclass(frozen=True)
class Snapshot:
    commit: str
    tree: str
    subject: str

    @property
    def turn(self) -> int | None:
        """The turn it was taken just before, if it was."""
        word, _, number = self.subject.partition(" ")
        return int(number) if word == "turn" and number.isdigit() else None


@dataclass(frozen=True)
class Undo:
    """What undoing a turn would do."""

    changes: list[Change]
    yours: list[str]  # of those files, the ones the person has changed since


@dataclass(frozen=True)
class Restored:
    changes: list[Change]
    before: str  # the snapshot after going back, and
    after: str  # the one from just before it: `reapply` goes from one to the other


STATUS = {"A": "added", "M": "changed", "D": "deleted", "T": "changed"}


class Checkpoints:
    def __init__(self, workspace: Path, home: Path, session_id: str) -> None:
        self.workspace = workspace.resolve()
        digest = hashlib.sha256(str(self.workspace).encode()).hexdigest()[:16]
        self.git_dir = home / "checkpoints" / f"{self.workspace.name}-{digest}"
        self.ref = f"refs/zwans/{session_id}"
        self.problem: str | None = None  # why checkpoints stopped, once they have
        self._working = 0  # turns and subagents changing files now
        self._compared: dict[tuple[str, str], dict[str, tuple[State, State]]] = {}
        if shutil.which("git") is None:
            self.problem = "git isn't installed, so turns can't be undone."

    @property
    def available(self) -> bool:
        return self.problem is None

    @asynccontextmanager
    async def during(self, turn: int, resumed: bool = False) -> AsyncIterator[None]:
        """Around `turn`, or the rest of it when it's `resumed`: a snapshot at each end, so
        that what changes in between is known to be the agent's."""
        self._working += 1
        try:
            await self._mark(f"again {turn}" if resumed else f"turn {turn}")
            yield
        finally:
            self._working -= 1
            # A subagent may still be at work, and then what comes next is the agent's too.
            await self._mark(f"{'again' if self._working else 'after'} {turn}")

    @asynccontextmanager
    async def working(self) -> AsyncIterator[None]:
        """Around a subagent that works outside the turns."""
        async with self.during(0, resumed=True):
            yield

    async def save(self, turn: int) -> None:
        """Snapshot the workspace before `turn`. A failure turns checkpoints off for the
        session instead of stopping the turn; `problem` says why."""
        await self._mark(f"turn {turn}")

    async def _mark(self, subject: str) -> None:
        if not self.available:
            return
        try:
            await self._ensure_repo()
            await self._commit(await self._snapshot(), subject)
        except TimeoutError:
            self.problem = (
                f"Snapshotting the workspace took over {SNAPSHOT_TIMEOUT:.0f} seconds, so "
                "checkpoints are off for this session. A .gitignore for big folders helps."
            )
        except CheckpointError as exc:
            self.problem = f"Checkpoints are off for this session: {exc}"
        except OSError as exc:  # the workspace was moved or deleted, or the disk is full, ...
            self.problem = f"Checkpoints are off for this session: {self._describe(exc)}"

    async def turns(self) -> dict[int, str]:
        """The turns with a checkpoint, and each one's latest snapshot commit. A turn redone
        after a rewind has its newer snapshot."""
        return {s.turn: s.commit for s in await self._log() if s.turn is not None}

    async def changes(self, turn: int) -> list[Change]:
        """What the agent changed in `turn`, and until the next one."""
        log = await self._log()
        first = self._find(log, turn)
        last = next((i for i in range(first + 1, len(log)) if log[i].turn is not None), len(log))
        ends = [*(s.tree for s in log[first + 1 : last + 1])]
        if last == len(log):
            ends.append(await self._snapshot())
        found: dict[str, tuple[State, State]] = {}
        for snapshot, end in zip(log[first:last], ends, strict=True):
            if _kind(snapshot) != "agent":
                continue
            for path, (before, after) in (await self._compare(snapshot.tree, end)).items():
                found[path] = (found[path][0] if path in found else before, after)
        return [_change(path, *states) for path, states in sorted(found.items())]

    async def ledger(self) -> tuple[Ledger, str]:
        """Who changed what since the session began, and the tree of the files as they are;
        nothing, and no tree, before its first turn."""
        log = await self._log()
        if not log:
            return Ledger(), ""
        now = await self._snapshot()
        return await self._ledger(log, now), now

    async def _ledger(self, log: list[Snapshot], now: str) -> Ledger:
        ledger = Ledger()
        ends = [*(s.tree for s in log[1:]), now]
        for step, (snapshot, end) in enumerate(zip(log, ends, strict=False)):
            changes = await self._compare(snapshot.tree, end)
            ledger.add(_kind(snapshot), step, snapshot.commit, changes)
        return ledger

    async def changed_since(self, tree: str) -> set[str]:
        """The files that differ from `tree`, a snapshot's from before. Raises CheckpointError
        when there's no such snapshot."""
        if not re.fullmatch(r"[0-9a-f]{40,64}", tree):
            raise CheckpointError(f"{tree!r} isn't a snapshot.")
        return set(await self._compare(tree, await self._snapshot()))

    async def content(self, blob: str) -> bytes:
        """A file's content, as a snapshot has it."""
        return await self._bytes("cat-file", "blob", blob)

    async def since_start(self, now: str = "") -> tuple[list[Change], str]:
        """Everything that has changed since the session began, whoever changed it: from its
        earliest checkpoint to the files as they are now, or to the snapshot `now`. Returns
        the changes and a unified diff of them."""
        turns = await self.turns()
        if not turns:
            return [], ""
        first = turns[min(turns)]
        now = now or await self._snapshot()
        changes = await self._diff(first, now)
        diff = await self._git("diff", "--no-renames", "--no-color", first, now, strip=False)
        return changes, diff

    async def undoing(self, turn: int) -> Undo:
        """What undoing `turn` and those after it would do, without doing it."""
        undo, _ = await self._undoing(turn, await self._snapshot())
        return undo

    async def _undoing(self, turn: int, now: str) -> tuple[Undo, dict[str, list[str]]]:
        """Also returns which snapshot each file comes back from."""
        log = await self._log()
        first = self._find(log, turn)
        files = (await self._ledger(log, now)).undoing(first)
        back: dict[str, list[str]] = {}
        for path, file in files.items():
            if file.before is not None:
                back.setdefault(file.commit, []).append(path)
        return (
            Undo(
                [_change(path, file.now, file.before) for path, file in sorted(files.items())],
                sorted(p for p, f in files.items() if f.yours or self._blocked(p, f.before)),
            ),
            back,
        )

    def _blocked(self, path: str, state: State) -> bool:
        """Whether something else is now where a file goes back to: a folder of its name, or
        a file where its folder was. Putting it back would delete that."""
        if state is None:
            return False
        target = self.workspace / path
        if target.is_dir() and not target.is_symlink():
            return state[0] != "160000"  # a repository inside this one is a folder
        return any(
            parent.is_file()
            for parent in target.parents
            if parent != self.workspace and parent.is_relative_to(self.workspace)
        )

    async def restore(self, turn: int, overwrite: bool = False) -> list[Change]:
        """Take back what `turn` and those after it changed. Returns what that changed."""
        return (await self.restore_keeping(turn, overwrite)).changes

    async def restore_keeping(self, turn: int, overwrite: bool = False) -> Restored:
        """`restore`, also returning the snapshots `reapply` needs to bring it back. Files only
        the person changed stay as they are. One that both changed raises YoursError, and nothing
        changes, unless `overwrite`: then the person's later changes to it go too."""
        now = await self._snapshot()
        undo, back = await self._undoing(turn, now)
        if undo.yours and not overwrite:
            raise YoursError(undo.yours, turn)
        after = await self._commit(now, "undo")
        self._remove(undo.changes)
        for commit, paths in back.items():
            await self._checkout(commit, paths)
        before = await self._commit(await self._snapshot(), "undone")
        return Restored(undo.changes, before, after)

    async def reapply(self, before: str, after: str) -> list[Change]:
        """Bring back what an undo took: the files that differ between the snapshots `before`
        and `after` go back to how they are in `after`. Files changed since the undo are left
        alone, unless the undo's own files are among them: then nothing changes, and
        CheckpointError names them. Returns what that changed."""
        now = await self._snapshot()
        theirs = {c.path for c in await self._diff(before, after)}
        since = sorted(c.path for c in await self._diff(before, now) if c.path in theirs)
        if since:
            one = len(since) == 1
            raise CheckpointError(
                f"{listed(since)} {'has' if one else 'have'} changed since the undo, and redoing "
                f"it would overwrite {'that' if one else 'those changes'}. Put "
                f"{'it back as it was' if one else 'them back as they were'} first."
            )
        await self._commit(now, "redo")
        redo = [c for c in await self._diff(now, after) if c.path in theirs]
        self._remove(redo)
        await self._checkout(after, [c.path for c in redo if c.status != "deleted"])
        await self._commit(await self._snapshot(), "redid")
        return redo

    async def branch(self, session_id: str) -> "Checkpoints":
        """Checkpoints for another session in the same workspace, starting with this one's
        snapshots, as a fork of this session needs so its turns can be undone too."""
        other = Checkpoints(self.workspace, self.git_dir.parent.parent, session_id)
        other.problem = self.problem
        head = await self._head() if self.available else ""
        if head:
            await self._git("update-ref", other.ref, head)
        return other

    def _remove(self, changes: list[Change]) -> None:
        for change in changes:
            if change.status == "deleted":
                (self.workspace / change.path).unlink(missing_ok=True)
                _remove_empty_parents(self.workspace / change.path, self.workspace)

    async def _checkout(self, commit: str, paths: list[str]) -> None:
        """Make these files as they are in `commit`."""
        if paths:
            await self._git(
                "--literal-pathspecs",
                "checkout",
                commit,
                "--pathspec-from-file=-",
                "--pathspec-file-nul",
                stdin="\0".join(paths),
            )

    async def _commit(self, tree: str, subject: str) -> str:
        parent = await self._head()
        args = ["commit-tree", tree, "-m", subject] + (["-p", parent] if parent else [])
        commit = await self._git(*args)
        await self._git("update-ref", self.ref, commit)
        return commit

    async def _log(self) -> list[Snapshot]:
        """The session's snapshots, oldest first."""
        if not self.available or not await self._head():
            return []
        out = await self._git("log", "--reverse", "--format=%H %T %s", self.ref)
        return [Snapshot(*line.split(" ", 2)) for line in out.splitlines()]

    @staticmethod
    def _find(log: list[Snapshot], turn: int) -> int:
        """Where the latest snapshot from before `turn` is."""
        for at in range(len(log) - 1, -1, -1):
            if log[at].turn == turn:
                return at
        raise CheckpointError(f"There's no checkpoint from before turn {turn}.")

    async def _compare(self, before: str, after: str) -> dict[str, tuple[State, State]]:
        """How each file that differs between two trees was and is."""
        if before == after:
            return {}
        known = self._compared.get((before, after))
        if known is None:
            out = await self._git(
                "diff-tree", "-r", "-z", "--raw", "--no-renames", before, after, strip=False
            )
            fields = out.split("\0")
            known = {}
            for what, path in zip(fields[::2], fields[1::2], strict=False):
                old_mode, new_mode, old, new, _ = what.removeprefix(":").split(" ")
                known[path] = (_state(old_mode, old), _state(new_mode, new))
            self._compared[before, after] = known
        return known

    async def _ensure_repo(self) -> None:
        if (self.git_dir / "HEAD").exists():
            return
        self.git_dir.parent.mkdir(parents=True, exist_ok=True)
        await self._git("init", "--quiet")
        (self.git_dir / "info").mkdir(exist_ok=True)
        (self.git_dir / "info" / "exclude").write_text("\n".join(EXCLUDED) + "\n")

    async def _snapshot(self) -> str:
        await self._git("add", "--all", ".")
        return await self._git("write-tree")

    async def _head(self) -> str:
        try:
            return await self._git("rev-parse", "--verify", "--quiet", self.ref)
        except CheckpointError:
            return ""

    async def _diff(self, before: str, after: str) -> list[Change]:
        out = await self._git(
            "diff", "--name-status", "--no-renames", "-z", before, after, strip=False
        )
        fields = out.split("\0")
        return [
            Change(STATUS.get(code[:1], "changed"), path)
            for code, path in zip(fields[::2], fields[1::2], strict=False)
            if code
        ]

    def _describe(self, exc: OSError) -> str:
        if not self.workspace.is_dir():
            return f"the workspace {self.workspace} no longer exists."
        message = exc.strerror or str(exc)
        return f"{message}: {exc.filename}" if exc.filename else message

    async def _git(self, *args: str, stdin: str | None = None, strip: bool = True) -> str:
        text = (await self._bytes(*args, stdin=stdin)).decode(errors="replace")
        return text.strip() if strip else text

    async def _bytes(self, *args: str, stdin: str | None = None) -> bytes:
        for _ in range(LOCK_WAITS):
            code, out, err = await self._run(*args, stdin=stdin)
            if code == 0:
                return out
            if LOCKED not in err:
                break
            # Another snapshot is being taken, as when the page asks for the changes just as
            # a turn ends, or another session works in the same folder.
            await asyncio.sleep(LOCK_WAIT)
        message = err.strip().splitlines()
        raise CheckpointError(message[-1] if message else f"git {args[0]} failed")

    async def _run(self, *args: str, stdin: str | None = None) -> tuple[int | None, bytes, str]:
        try:
            process = await asyncio.create_subprocess_exec(
                "git",
                f"--git-dir={self.git_dir}",
                f"--work-tree={self.workspace}",
                "-c",
                "core.autocrlf=false",
                "-c",
                "core.quotePath=false",
                *args,
                cwd=self.workspace,
                env={**os.environ, **AUTHOR},
                stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:  # git can't start in a workspace that's gone
            raise CheckpointError(self._describe(exc)) from exc
        try:
            out, err = await asyncio.wait_for(
                process.communicate(stdin.encode() if stdin is not None else None),
                SNAPSHOT_TIMEOUT,
            )
        except TimeoutError:
            process.kill()
            await process.wait()
            raise
        return process.returncode, out, err.decode(errors="replace")


def listed(paths: list[str], most: int = 4) -> str:
    """ "a.py, b.py and 3 more"."""
    more = f" and {len(paths) - most} more" if len(paths) > most else ""
    return ", ".join(paths[:most]) + more


def _kind(snapshot: Snapshot) -> Kind:
    return AFTER.get(snapshot.subject.partition(" ")[0], "you")


def _state(mode: str, blob: str) -> State:
    return None if mode == "000000" else (mode, blob)


def _change(path: str, before: State, after: State) -> Change:
    status = "added" if before is None else "deleted" if after is None else "changed"
    return Change(status, path)


def _remove_empty_parents(path: Path, root: Path) -> None:
    folder = path.parent
    while folder != root and folder.is_relative_to(root):
        try:
            folder.rmdir()  # only succeeds when empty
        except OSError:
            return
        folder = folder.parent
