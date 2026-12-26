"""One pull request as GitHub has it now, read with the `gh` command: its state, its checks,
what people wrote on it, and why a check failed. It only reads; following.py acts on it.

Check logs and comments are written by strangers, so whatever goes on to the model is first
made safe to quote (`quoted`): nothing invisible, no comment hidden from GitHub's page, no
tag that Zwans uses for its own notes, and every line marked as a quotation. Whose comments
count is asked of GitHub, never read off the comment: only people who can write to the
repository are acted on, and a bot is never one of them, whatever it calls itself.
"""

import asyncio
import json
import re
import shutil
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from zwans.tools import ci
from zwans.tools.base import ToolError
from zwans.tools.logs import group_lines, shape

VIEW = (
    "number,title,url,state,headRefName,headRefOid,baseRefName,author,mergeable,"
    "reviewDecision,updatedAt,statusCheckRollup"
)
PULL_URL = re.compile(r"^https://([^/\s]+)/([\w.-]+)/([\w.-]+)/pull/(\d+)$")
JOB_URL = re.compile(r"^https://([^/\s]+)/([\w.-]+)/([\w.-]+)/actions/runs/\d+/job/(\d+)")
LOGIN = re.compile(r"^[A-Za-z0-9-]+$")
THREADS = (
    "query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n)"
    "{reviewThreads(last:100){nodes{isResolved comments(first:100){nodes{databaseId}}}}}}}"
)
FAILED = {"FAILURE", "TIMED_OUT", "STARTUP_FAILURE", "ERROR"}
PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}
COMMENT_CHARS = 4_000
HUNK_LINES = 12
# The line every failed step ends with, which says nothing about why.
EXIT_LINE = re.compile(r"process completed with exit code", re.I)
# Tags that mark Zwans's own notes to the model, and the ones chat formats use for who speaks.
FRAMING = re.compile(
    r"<(?=\s*/?\s*(?:goal|plan-mode|agent|study|attachment|background-job|tools_ready|quoted|"
    r"instructions|mcp_server_instructions|system|user|human|assistant|tool|function|"
    r"important|untrusted)[\w-]*[\s>/:])",
    re.I,
)
HIDDEN = re.compile(r"<!--.*?(?:-->|\Z)", re.S)

type State = Literal["passed", "failed", "pending", "other"]


class PullError(Exception):
    """gh couldn't say. `lasting` when asking again won't help."""

    def __init__(self, message: str, lasting: bool = False) -> None:
        super().__init__(message)
        self.lasting = lasting


@dataclass(frozen=True)
class Check:
    name: str
    state: State
    url: str = ""
    job: int | None = None  # its GitHub Actions job, whose log can be read


@dataclass(frozen=True)
class View:
    number: int
    url: str
    title: str
    state: str  # OPEN, MERGED or CLOSED
    branch: str
    head: str
    base: str
    author: str
    conflicts: bool
    decision: str  # APPROVED, CHANGES_REQUESTED, REVIEW_REQUIRED or ""
    updated: str
    checks: tuple[Check, ...] = ()

    def named(self, state: State) -> list[Check]:
        return [check for check in self.checks if check.state == state]


@dataclass(frozen=True)
class Comment:
    id: str
    author: str
    body: str
    url: str
    created: str
    writes: bool  # its author can write to the repository, so it's acted on
    where: str = ""  # the file and line, for one on the diff
    hunk: str = ""  # the end of the diff it's on
    thread: str = ""  # the comment that started its thread, for one on the diff


@dataclass(frozen=True)
class Failure:
    """A failed job, and what its log says went wrong."""

    check: Check
    text: str  # for the model, not yet quoted
    signs: frozenset[str] = field(default_factory=frozenset)  # its error lines' shapes


class Pull:
    """The pull request `url` names, looked at from the project in `root`."""

    def __init__(self, gh: str, root: Path, url: str) -> None:
        match = PULL_URL.match(url)
        if match is None:
            raise PullError(f"gh gave an address that isn't a pull request's: {url[:200]}", True)
        self.gh, self.root, self.url = gh, str(root), url
        self.host, self.owner, self.name, number = match.groups()
        self.number = int(number)
        self._writers: dict[str, bool] = {}
        self._failures: dict[int, Failure] = {}

    @classmethod
    async def find(cls, root: Path, number: int | None = None) -> tuple["Pull", View]:
        """The pull request `number`, or the current branch's. Raises PullError."""
        gh = shutil.which("gh")
        if gh is None:
            raise PullError(
                "Following a pull request needs GitHub's gh command. Install it from "
                "https://cli.github.com and run `gh auth login`.",
                True,
            )
        which = [str(number)] if number is not None else []
        data = await _json(gh, ["pr", "view", *which, "--json", VIEW], str(root))
        view = _view(data)
        return cls(gh, root, view.url), view

    @property
    def slug(self) -> str:
        return f"{self.owner}-{self.name}-{self.number}".lower()

    async def view(self) -> View:
        repo = f"{self.host}/{self.owner}/{self.name}"
        argv = ["pr", "view", str(self.number), "--repo", repo, "--json", VIEW]
        return _view(await _json(self.gh, argv, self.root))

    # -- what people wrote

    async def comments(self) -> list[Comment]:
        """What's been written on it and not resolved, oldest first: comments, reviews with
        something to say, and comments on the diff."""
        talk, reviews, inline = await asyncio.gather(
            self._list(f"issues/{self.number}/comments"),
            self._list(f"pulls/{self.number}/reviews"),
            self._list(f"pulls/{self.number}/comments"),
        )
        resolved = await self._resolved() if inline else set()
        found = [await self._comment("comment", item) for item in talk]
        for item in reviews:
            # An approval's note asks for nothing, and a pending review is the person's own draft.
            if item.get("state") in ("COMMENTED", "CHANGES_REQUESTED"):
                found.append(await self._comment("review", item))
        for item in inline:
            if item.get("id") not in resolved:
                found.append(await self._comment("inline", item))
        said = [comment for comment in found if comment.body]
        return sorted(said, key=lambda comment: comment.created)

    async def _comment(self, kind: str, item: dict[str, Any]) -> Comment:
        user = item.get("user") if isinstance(item.get("user"), dict) else {}
        assert isinstance(user, dict)
        author = str(user.get("login") or "ghost")
        body = str(item.get("body") or "").strip()
        writes = bool(body) and user.get("type") == "User" and await self._can_write(author)
        where = ""
        if kind == "inline":
            line = item.get("line") or item.get("original_line")
            where = f"{item.get('path')}:{line}" if line else str(item.get("path"))
        return Comment(
            id=f"{kind}-{item.get('id')}",
            author=author,
            body=body,
            url=str(item.get("html_url") or ""),
            created=str(item.get("created_at") or item.get("submitted_at") or ""),
            writes=writes,
            where=where,
            hunk=str(item.get("diff_hunk") or ""),
            thread=f"inline-{item.get('in_reply_to_id') or item.get('id')}" if where else "",
        )

    async def _can_write(self, login: str) -> bool:
        """Whether GitHub says this person can push to the repository. When it won't say, as
        to someone who can't push there themselves, they're taken not to."""
        if login not in self._writers:
            if not LOGIN.match(login):
                return False
            try:
                found = await self._api(f"collaborators/{login}/permission")
            except PullError as exc:
                if not re.search(r"HTTP 40[34]|must have push access", str(exc), re.I):
                    raise  # the network, or a limit: ask again later
                found = {}
            level = found.get("permission") if isinstance(found, dict) else None
            self._writers[login] = level in ("admin", "write")
        return self._writers[login]

    async def _resolved(self) -> set[int]:
        """The comments on the diff whose threads are resolved."""
        names = ["-f", f"o={self.owner}", "-f", f"r={self.name}", "-F", f"n={self.number}"]
        argv = ["api", "graphql", "--hostname", self.host, *names, "-f", f"query={THREADS}"]
        data = await _json(self.gh, argv, self.root)
        try:
            threads = data["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]
            done = [thread["comments"]["nodes"] for thread in threads if thread["isResolved"]]
            return {int(comment["databaseId"]) for nodes in done for comment in nodes}
        except (KeyError, TypeError, ValueError) as exc:
            raise PullError("gh sent review threads that couldn't be read.") from exc

    # -- why checks failed

    async def failure(self, check: Check) -> Failure | None:
        """What a failed check's log says, or None for one with no log on GitHub Actions."""
        if check.job is None:
            return None
        if check.job not in self._failures:
            job = await self._api(f"actions/jobs/{check.job}")
            if not isinstance(job, dict):
                raise PullError("gh sent a job that couldn't be read.")
            repo = f"{self.host}/{self.owner}/{self.name}"
            argv = ["run", "view", "--repo", repo, "--job", str(check.job), "--log-failed"]
            log, problem = "", ""
            try:
                log = await _run(self.gh, argv, self.root, ci.LOG_TIMEOUT)
            except PullError as exc:
                if exc.lasting:
                    raise
                problem = str(exc)
            own = ci._split_log(log)
            lines = ci.job_lines(job, own, problem)
            if problem:
                lines.append(f"  Its log isn't available: {problem[:300]}")
            steps = ci.failed_steps(job, own)
            signs = _signs([line for _, step in steps for line in step])
            if not signs:  # no log: which steps failed is all there is to compare
                signs = frozenset(heading for heading, _ in steps)
            found = Failure(check, "\n".join(lines), signs)
            if problem:
                return found  # its log may be there next time
            self._failures[check.job] = found
        return self._failures[check.job]

    async def also_on_base(self, base: str, failed: list[Check]) -> set[Check]:
        """The checks among `failed` whose failure the base branch's latest commit has too.
        Only when that can be told: the check failed there, and its log there holds every
        error the pull request's does."""
        if not failed:
            return set()
        ref = quote(base, safe="")
        data = await self._api(f"commits/{ref}/check-runs?per_page=100")
        runs = data.get("check_runs") if isinstance(data, dict) else None
        there: dict[str, list[Check]] = {}
        for run in runs or []:
            if run.get("status") == "completed":
                state = _state(str(run.get("conclusion") or ""))
                found = _check(str(run.get("name")), state, str(run.get("details_url") or ""))
                there.setdefault(found.name, []).append(found)
        if any(check.job is None for check in failed):
            data = await self._api(f"commits/{ref}/status")
            for status in (data.get("statuses") if isinstance(data, dict) else None) or []:
                state = _state(str(status.get("state") or "").upper())
                found = _check(str(status.get("context")), state, "")
                there.setdefault(found.name, []).append(found)
        return {check for check in failed if await self._same(check, there.get(check.name, []))}

    async def _same(self, check: Check, base: list[Check]) -> bool:
        # Two workflows can each have a job of this name: it's told only when all agree.
        if not base or any(each.state != "failed" for each in base):
            return False
        mine = await self.failure(check)
        if mine is None:
            return True  # nothing to read on either side, and it fails on both
        others = [await self.failure(each) for each in base]
        return all(other is not None and mine.signs <= other.signs for other in others)

    # -- gh

    async def _api(self, path: str) -> Any:
        full = f"repos/{self.owner}/{self.name}/{path}"
        return await _json(self.gh, ["api", "--hostname", self.host, full], self.root)

    async def _list(self, path: str) -> list[dict[str, Any]]:
        """Every page of a list. Older versions of gh print each page as a list of its own."""
        full = f"repos/{self.owner}/{self.name}/{path}?per_page=100"
        argv = ["api", "--hostname", self.host, "--paginate", full]
        text = (await _run(self.gh, argv, self.root)).strip()
        items: list[dict[str, Any]] = []
        try:
            while text:
                page, end = json.JSONDecoder().raw_decode(text)
                items += [item for item in page if isinstance(item, dict)]
                text = text[end:].lstrip()
        except (ValueError, TypeError) as exc:
            raise PullError("gh sent comments that couldn't be read.") from exc
        return items


async def _run(gh: str, argv: list[str], root: str, timeout: float = ci.TIMEOUT) -> str:
    try:
        code, output = await ci._gh(gh, argv, root, timeout)
    except ToolError as exc:
        raise PullError(str(exc)) from exc
    if code != 0:
        problem = ci._gh_problem(output)
        raise PullError(str(problem), isinstance(problem, ci.SignedOut))
    return output


async def _json(gh: str, argv: list[str], root: str) -> Any:
    output = await _run(gh, argv, root)
    try:
        return json.loads(output)
    except ValueError as exc:
        raise PullError(f"gh {argv[0]} sent something that isn't JSON.") from exc


def _view(data: Any) -> View:
    if not isinstance(data, dict) or not isinstance(data.get("number"), int):
        raise PullError("gh sent a pull request that couldn't be read.")
    checks = []
    for item in data.get("statusCheckRollup") or []:
        if item.get("__typename") == "StatusContext":  # an outside service's
            state = _state(str(item.get("state") or ""))
            checks.append(_check(str(item.get("context")), state, str(item.get("targetUrl") or "")))
        else:
            over = item.get("status") == "COMPLETED"
            state = _state(str(item.get("conclusion") or "")) if over else "pending"
            url = str(item.get("detailsUrl") or "")
            checks.append(_check(str(item.get("name")), state, url))
    author = data.get("author")
    return View(
        number=data["number"],
        url=str(data.get("url") or ""),
        title=named(str(data.get("title") or "")),
        state=str(data.get("state") or ""),
        branch=str(data.get("headRefName") or ""),
        head=str(data.get("headRefOid") or ""),
        base=str(data.get("baseRefName") or ""),
        author=str(author.get("login") or "") if isinstance(author, dict) else "",
        conflicts=data.get("mergeable") == "CONFLICTING",
        decision=str(data.get("reviewDecision") or ""),
        updated=str(data.get("updatedAt") or ""),
        checks=tuple(checks),
    )


def _check(name: str, state: State, url: str) -> Check:
    match = JOB_URL.match(url)
    return Check(named(name), state, url, int(match.group(4)) if match else None)


def _state(conclusion: str) -> State:
    upper = conclusion.upper()
    if upper in PASSED:
        return "passed"
    if upper in FAILED:
        return "failed"
    return "pending" if upper in ("PENDING", "EXPECTED", "") else "other"


def _signs(lines: list[str]) -> frozenset[str]:
    """What makes a failure the same one next time: the shapes of its error lines, without
    their numbers and times, or of its last lines when none says it's an error."""
    lines = [line for line in ci.meaningful(lines) if not EXIT_LINE.search(line)]
    errors = {shape(g.example) for g in group_lines(lines, None)[0] if g.level == 2}
    return frozenset(errors or {shape(line) for line in lines[-5:]})


# -- strangers' text


def plain(text: str) -> str:
    """`text` as it looks: without escape codes, and without characters that draw nothing or
    change the direction, which could say something to the model that a person can't see."""
    text = "\n".join(ci.ANSI.sub("", text).splitlines())
    return "".join(c for c in text if c in "\n\t" or not unicodedata.category(c).startswith("C"))


def named(text: str, most: int = 60) -> str:
    """A stranger's name for something (a check, a title) on one short line."""
    return shortened(FRAMING.sub("&lt;", plain(text)).replace("`", "'"), most)


def shortened(text: str, most: int) -> str:
    """Strangers' text on one short line, for the person."""
    line = " ".join(plain(text).split())
    return line if len(line) <= most else line[: most - 1] + "…"


def quoted(text: str) -> str:
    """Strangers' text for the model: what a person would see of it, with each line marked,
    so no line of it can pass for the end of the quotation, or for one of Zwans's notes."""
    text = FRAMING.sub("&lt;", plain(text))
    return "\n".join(f"| {line}".rstrip() for line in text.split("\n"))


def visible(body: str) -> str:
    """A comment as GitHub shows it: what's inside <!-- --> isn't on the page, so the person
    never saw it."""
    text = HIDDEN.sub("[a hidden comment was taken out here]", body)
    return text if len(text) <= COMMENT_CHARS else text[:COMMENT_CHARS] + " […]"


def count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def listed(names: list[str], most: int = 3) -> str:
    """`names` on one line, each once: "lint, test and 2 more"."""
    each = [f"{name} ({n})" if n > 1 else name for name, n in Counter(names).items()]
    more = f" and {len(each) - most} more" if len(each) > most else ""
    return ", ".join(each[:most]) + more
