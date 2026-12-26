"""Where sign-ins to MCP servers are kept (mcp/oauth.py makes them): ~/.zwans/mcp-auth/, one
file per server, in a folder only you can open.

A file is named by its server's exact address, and holds that address too, so pointing a
server's name somewhere else in the config never sends one server's token to another. It's
written whole and moved into place, readable only by you.

The agent's tools can't read it: `private_rules` refuses the calls that name it, the file
tools stay in the workspace anyway, and Seatbelt keeps it from commands.
"""

import asyncio
import contextlib
import hashlib
import os
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import IO

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from zwans.policy.rules import Rule

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

FOLDER = "mcp-auth"
LOCK_TIMEOUT = 45.0  # seconds to wait for another refresh of the same sign-in


class Saved(BaseModel):
    """One server's sign-in. The secrets stay out of its repr, and so out of tracebacks."""

    model_config = ConfigDict(hide_input_in_errors=True)

    name: str  # the server's name in the config, for `zwans mcp logout`
    url: str
    resource: str  # what the tokens are for, as the server names itself
    issuer: str  # who issued them
    token_endpoint: str
    revocation_endpoint: str | None = None
    client_id: str
    client_secret: str = Field(default="", repr=False)
    auth_method: str = "none"  # how the client says who it is: none, or client_secret_*
    scope: str = ""  # what was asked for
    wanted: str = ""  # what the server has since said a call needs
    access_token: str = Field(default="", repr=False)
    refresh_token: str = Field(default="", repr=False)
    expires_at: float | None = None

    @property
    def usable(self) -> bool:
        """Whether calls can be made with it, perhaps after a refresh."""
        return bool(self.refresh_token) or (bool(self.access_token) and not self.expired)

    @property
    def expired(self) -> bool:
        # A little early, so a token doesn't run out on its way there.
        return self.expires_at is not None and time.time() > self.expires_at - 30


class LockTimeout(Exception):
    pass


class TokenStore:
    def __init__(self, home: Path) -> None:
        self.folder = home / FOLDER

    def _path(self, url: str) -> Path:
        return self.folder / f"{hashlib.sha256(url.encode()).hexdigest()[:32]}.json"

    def load(self, url: str) -> Saved | None:
        saved = _read(self._path(url))
        return saved if saved is not None and saved.url == url else None

    def named(self, name: str) -> list[Saved]:
        """Every sign-in made under this name, for one whose address has changed since."""
        found = [_read(path) for path in sorted(self.folder.glob("*.json"))]
        return [saved for saved in found if saved is not None and saved.name == name]

    def save(self, saved: Saved) -> None:
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        # mkstemp makes a new file that only this user can read, from the start.
        handle, temporary = tempfile.mkstemp(dir=self.folder, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as f:
                f.write(saved.model_dump_json(indent=2) + "\n")
            _patiently(lambda: os.replace(temporary, self._path(saved.url)))
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            raise

    def delete(self, url: str) -> None:
        self._path(url).unlink(missing_ok=True)

    @contextlib.asynccontextmanager
    async def locked(self, url: str) -> AsyncIterator[None]:
        """Held while a sign-in is read and changed. A refresh token often works once, so two
        sessions, or two `zwans`, refreshing at the same time would sign each other out."""
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(self._path(url).with_suffix(".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        with os.fdopen(descriptor, "r+b") as handle:
            deadline = time.monotonic() + LOCK_TIMEOUT
            while not _try_lock(handle):
                if time.monotonic() > deadline:
                    raise LockTimeout
                await asyncio.sleep(0.02)
            try:
                yield
            finally:
                _unlock(handle)


def private_rules(home: Path, workspace: Path) -> list[Rule]:
    """Deny rules for the calls that name the sign-ins' folder, whether by the file tools (when
    the workspace holds Zwans's home) or in a command. One that gets there without naming it
    is outside the workspace, so it asks, or runs in a sandbox that keeps it out."""
    # By its name in a command. The second is from inside Zwans's home, where a race's copies of
    # a project are.
    rules = [f"Bash(*/{home.name}/{FOLDER}*)", f"Bash(*../{FOLDER}*)"]
    folder, workspace = (home / FOLDER).resolve(), workspace.resolve()
    if folder.is_relative_to(workspace):
        # The exact folder: a pattern that starts with **/ would cover every folder there is,
        # since any of them could hold it.
        inside = folder.relative_to(workspace).as_posix()
        pattern = "**" if inside == "." else f"{inside}/**"
        rules += [f"Read({pattern})", f"Edit({pattern})"]
    return [Rule.parse(rule, "built in") for rule in rules]


def _read(path: Path) -> Saved | None:
    try:
        return Saved.model_validate_json(_patiently(path.read_bytes))
    except (OSError, ValidationError):
        return None  # none, or one that can't be used: signing in again replaces it


def _patiently[T](action: Callable[[], T]) -> T:
    """Windows refuses to replace a file while it's being read, and the other way around, for
    the moment that takes."""
    for _ in range(20):
        try:
            return action()
        except PermissionError:
            if sys.platform != "win32":
                raise
            time.sleep(0.01)
    return action()


if sys.platform == "win32":

    def _try_lock(handle: IO[bytes]) -> bool:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(handle: IO[bytes]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:

    def _try_lock(handle: IO[bytes]) -> bool:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(handle: IO[bytes]) -> None:
        fcntl.flock(handle, fcntl.LOCK_UN)
