"""The branch a pull request is made from, as following.py works on it: checked out in the
person's own folder, perhaps beside changes of theirs, and pushed to by others too.

It never moves anything of theirs. A commit takes the files it's given and no others, what
others pushed comes in only by fast-forward, and nothing is pushed by force or anywhere but
to that branch. When one of those can't be done, it raises Halt with why.
"""

import hashlib
import os
from pathlib import Path

from pydantic import BaseModel

from zwans.pulls import View, plain
from zwans.replay import SECRETS
from zwans.shipping import _git, _last_lines
from zwans.shipping import state as git_state

BIG_FILE = 10_000_000  # bytes; a bigger one is compared by its size and time


class FollowError(Exception):
    """Following can't start; the message says why, and what would help."""


class Halt(Exception):
    """The follow ends here."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason, self.detail = reason, detail


class Snapshot(BaseModel):
    """The files that differ from the commit checked out, each by a hash of what's in it."""

    head: str
    files: dict[str, str]


class Branch:
    """The pull request's branch, checked out in the project, and where it's pushed."""

    def __init__(self, root: Path, local: str, remote: str, name: str, hooks: bool) -> None:
        self.root, self.local, self.remote, self.name = root, local, remote, name
        # Commands in a sandbox could change what a git hook runs, and git runs hooks outside
        # it. So for a session whose commands are sandboxed, hooks are off.
        self.options = [] if hooks else ["-c", "core.hooksPath=/dev/null"]
        self.head = ""  # what's on the remote, as far as is known

    @classmethod
    async def checked_out(cls, folder: Path, view: View, hooks: bool) -> "Branch":
        """The branch, up to date with its remote. Raises FollowError when this folder isn't
        on it, or has commits that aren't pushed."""
        found = await git_state(folder)
        if found.problem:
            raise FollowError(found.problem)
        _, top, _ = await _git(folder, "rev-parse", "--show-toplevel")
        root, local = Path(top.strip()), found.branch
        _, merges, _ = await _git(root, "config", f"branch.{local}.merge")
        if view.branch not in (local, merges.strip().removeprefix("refs/heads/")):
            raise FollowError(
                f"This folder is on {local}, and #{view.number}'s branch is {view.branch}. "
                f"Switch to it first: gh pr checkout {view.number}"
            )
        ref = f"refs/heads/{local}"
        _, remote, _ = await _git(root, "for-each-ref", "--format=%(push:remotename)", ref)
        branch = cls(root, local, remote.strip() or "origin", view.branch, hooks)
        try:
            branch.head = await branch._fetch()
            if branch.head != view.head:
                raise FollowError(
                    f"{branch.remote}'s {view.branch} isn't what GitHub shows for "
                    f"#{view.number}. If someone has just pushed, try again in a moment."
                )
            head = await branch.at()
            if head != branch.head:
                await branch._forward(head, branch.head)
        except Halt as halt:
            raise FollowError(halt.detail) from halt
        return branch

    async def at(self) -> str:
        """The commit checked out. Raises Halt when it's no longer this branch's."""
        _, name, _ = await _git(self.root, "symbolic-ref", "--quiet", "--short", "HEAD")
        if name.strip() != self.local:
            raise Halt("moved", f"The folder isn't on {self.local} any more.")
        _, head, _ = await _git(self.root, "rev-parse", "HEAD")
        return head.strip()

    async def catch_up(self) -> bool:
        """Bring in what others pushed; whether there was anything. Raises Halt when that
        can't be done without losing something."""
        remote = await self._fetch()
        if remote == self.head:
            return False
        if not await self._follows(self.head, remote):
            raise Halt("moved", f"{self.name}'s history was rewritten on {self.remote}.")
        await self._forward(await self.at(), remote)
        self.head = remote
        return True

    async def _fetch(self) -> str:
        ref = f"refs/heads/{self.name}"
        options = ["--quiet", "--no-tags", "--no-recurse-submodules"]
        code, _, err = await _git(self.root, "fetch", *options, "--", self.remote, ref)
        if code != 0:
            raise Halt("error", f"Couldn't fetch {self.name}: {_last_lines(err)}")
        _, head, _ = await _git(self.root, "rev-parse", "FETCH_HEAD")
        return head.strip()

    async def _forward(self, local: str, remote: str) -> None:
        if local == remote:
            return
        if await self._follows(remote, local):
            raise Halt("moved", f"{self.local} has commits that aren't pushed. Push them first.")
        if not await self._follows(local, remote):
            raise Halt(
                "moved",
                f"{self.local} here and on {self.remote} have gone different ways, and it "
                "won't overwrite either.",
            )
        code, _, _ = await _git(self.root, *self.options, "merge", "--ff-only", "--quiet", remote)
        if code != 0:
            raise Halt(
                "moved",
                f"Someone pushed to {self.name}, and their commits change files that have "
                "uncommitted changes here.",
            )

    async def _follows(self, older: str, newer: str) -> bool:
        code, _, _ = await _git(self.root, "merge-base", "--is-ancestor", older, newer)
        return code == 0

    async def snapshot(self) -> Snapshot:
        """How the files stand. Nothing is written to the repository."""
        head = await self.at()
        code, out, err = await _git(
            self.root,
            "--no-optional-locks",
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--no-renames",
        )
        if code != 0:
            raise Halt("error", f"git status failed: {_last_lines(err)}")
        paths = [entry[3:] for entry in out.split("\0") if entry]
        return Snapshot(head=head, files={path: _hash(self.root / path) for path in paths})

    async def changed(self, before: Snapshot, after: Snapshot) -> set[str]:
        """The files that changed between two snapshots, committed meanwhile or not."""
        paths = {*before.files, *after.files}
        found = {path for path in paths if before.files.get(path) != after.files.get(path)}
        if before.head != after.head:
            # What was uncommitted and is now committed as it was hasn't changed: but it's
            # in a commit that would be pushed, so it counts.
            found |= await self.committed(before.head, after.head)
        return found

    async def committed(self, older: str, newer: str) -> set[str]:
        if older == newer:
            return set()
        if not await self._follows(older, newer):
            raise Halt("moved", f"{self.local}'s history was rewritten during the round.")
        _, out, _ = await _git(self.root, "diff", "--name-only", "--no-renames", "-z", older, newer)
        return {path for path in out.split("\0") if path}

    async def commit(self, paths: list[str], message: str) -> None:
        """Commit these files and no others, whatever else is changed or staged."""
        exact = "--literal-pathspecs"  # a file may be called `*`
        code, _, err = await _git(self.root, exact, "add", "--all", "--", *paths)
        if code == 0:
            options = [*self.options, exact, "commit", "--quiet", "--file", "-"]
            code, out, err = await _git(self.root, *options, "--", *paths, stdin=message)
            err = err.strip() or out
        if code != 0:
            await _git(self.root, exact, "reset", "--quiet", "--", *paths)
            raise Halt("error", f"git commit failed: {_last_lines(err)}")

    async def push(self) -> str:
        """Push what's checked out to the pull request's branch, never by force."""
        head = await self.at()
        options = ["--quiet", "--no-follow-tags", "--recurse-submodules=no"]
        target = f"{head}:refs/heads/{self.name}"
        code, _, err = await _git(
            self.root, *self.options, "push", *options, "--", self.remote, target
        )
        if code != 0:
            raise Halt(
                "moved",
                f"Its fix is committed here as {head[:7]}, but the push was refused: "
                f"{_last_lines(plain(err))}",
            )
        self.head = head
        return head

    async def adds_a_key(self, paths: list[str]) -> str:
        """The first of `paths` that now holds something shaped like a key and didn't."""
        for path in paths:
            try:
                now = (self.root / path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue  # deleted
            found = {match.group(0) for pattern in SECRETS for match in pattern.finditer(now)}
            if found:
                _, was, _ = await _git(self.root, "show", f"{self.head}:{path}")
                if any(key not in was for key in found):
                    return path
        return ""


def _hash(path: Path) -> str:
    try:
        if path.is_symlink():
            return f"link {os.readlink(path)}"
        if path.is_dir():
            return "folder"
        stat = path.stat()
        if stat.st_size > BIG_FILE:
            return f"{stat.st_size} {stat.st_mtime_ns}"
        return f"{stat.st_mode & 0o111:o} {hashlib.sha256(path.read_bytes()).hexdigest()}"
    except OSError:
        return "gone"
