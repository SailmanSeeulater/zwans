"""The GitHub tool: find repositories on a topic, see what's in one, and read its files.

How others solved something is often the best explanation of it. WebFetch can read a file whose
address is known; this finds the repository, says whether it's used and looked after, and lists
its files, so the one worth reading can be picked.

It only ever asks as nobody in particular: no token is sent, even when the environment holds
one, so it sees what's public and nothing else. GitHub allows that 60 requests an hour and 10
searches a minute. Files come from raw.githubusercontent.com, which doesn't count towards it.
"""

import asyncio
import re
import time
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field

from zwans.tools.base import ToolContext, ToolError, ToolOutput
from zwans.tools.study import Holder
from zwans.tools.web_pinned import PinnedTransport, Resolver, resolve

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
HEADERS = {
    "User-Agent": "Zwans (a coding agent reading public code for its user)",
    "Accept": "application/vnd.github+json",
}
TIMEOUT = 20.0
MAX_BYTES = 1_000_000  # of one file
README_CHARS = 6_000
FILE_LINES = 400  # of a file shown at once
FILE_CHARS = 40_000
MOST_FILES = 250  # listed for one repository
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
# Folders whose files say little about how a thing is done.
DULL = re.compile(r"(^|/)(node_modules|vendor|dist|build|third_party|\.github|\.git)/")


class GitHubInput(BaseModel):
    action: Literal["search", "repo", "read"] = Field(
        description=(
            "search finds repositories by query; repo shows one's description, README and "
            "files; read gives one file of it."
        )
    )
    query: str = Field(
        default="",
        max_length=200,
        description=(
            "For search: words, and GitHub's qualifiers if they help, as "
            "'crdt text editor language:typescript stars:>200'."
        ),
    )
    repo: str = Field(default="", description="For repo and read: owner/name.")
    path: str = Field(
        default="",
        description="For read: the file. For repo: a folder, to list only what's in it.",
    )
    offset: int = Field(default=1, ge=1, description="For read: the line to start at.")
    count: int = Field(default=8, ge=1, le=20, description="For search: how many to return.")


class GitHubTool:
    name = "GitHub"
    description = (
        "Look at public code on GitHub: search repositories by topic, see one's README and "
        "files, and read a file. Use it to learn how others do something. Prefer repositories "
        "that are used and still maintained, and read the files that do the thing itself, not "
        "only the README. For an issue or a pull request, use WebFetch with its address."
    )
    input_model = GitHubInput
    read_only = False  # it sends a request out, so it's judged by its host

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Resolver = resolve,
    ) -> None:
        self.transport = transport
        self.resolver = resolver
        self.parent: Holder | None = None  # set by the Session it's given to

    def host(self, args: dict[str, Any]) -> str:
        return "raw.githubusercontent.com" if args.get("action") == "read" else "api.github.com"

    async def run(self, args: GitHubInput, ctx: ToolContext) -> ToolOutput:
        said = await self._ask(args)
        if self.parent is not None and self.parent.study is not None:
            said += self.parent.study.reminder(self.name, args.model_dump())
        return ToolOutput(content=said)

    async def _ask(self, args: GitHubInput) -> str:
        transport = self.transport or PinnedTransport(self.resolver)
        async with httpx.AsyncClient(
            transport=transport, timeout=TIMEOUT, headers=HEADERS, follow_redirects=True
        ) as client:
            if args.action == "search":
                return await self._search(client, args)
            repo = args.repo.strip().removeprefix("https://github.com/").strip("/")
            if not REPO.match(repo) or ".." in repo:
                raise ToolError("Give repo as owner/name, such as python/cpython.")
            if args.action == "repo":
                return await self._repo(client, repo, args.path)
            return await self._read(client, repo, args)

    async def _search(self, client: httpx.AsyncClient, args: GitHubInput) -> str:
        if not args.query.strip():
            raise ToolError("A search needs a query.")
        params = {"q": args.query, "per_page": str(args.count)}
        data = await _json(client, f"{API}/search/repositories", params)
        items = [item for item in data.get("items", []) if isinstance(item, dict)]
        if not items:
            return (
                f"No repositories for {args.query!r}. Try fewer or more general words: it "
                "matches names, descriptions and topics, not code."
            )
        lines = [f"{data.get('total_count', len(items)):,} repositories; the best matches:"]
        for item in items:
            lines.append(f"\n{item.get('full_name')}  {_about(item)}")
            if item.get("description"):
                lines.append(f"  {str(item['description'])[:240]}")
        return "\n".join(lines)

    async def _repo(self, client: httpx.AsyncClient, repo: str, folder: str) -> str:
        info, tree = await asyncio.gather(
            _json(client, f"{API}/repos/{repo}"),
            _json(client, f"{API}/repos/{repo}/git/trees/HEAD", {"recursive": "1"}),
        )
        files = [
            (str(entry["path"]), int(entry.get("size") or 0))
            for entry in tree.get("tree", [])
            if isinstance(entry, dict) and entry.get("type") == "blob" and entry.get("path")
        ]
        lines = [f"{info.get('full_name', repo)}  {_about(info)}"]
        if info.get("description"):
            lines.append(str(info["description"]))
        if info.get("archived"):
            lines.append("Archived: nobody maintains it any more.")
        inside = folder.strip("/")
        if inside:
            files = [(p, size) for p, size in files if p.startswith(f"{inside}/")]
            if not files:
                raise ToolError(f"{repo} has no folder {inside}. Leave path out to see its files.")
        else:
            readme = next((p for p, _ in files if re.match(r"(?i)^readme(\.\w+)?$", p)), None)
            if readme is not None:
                text = await _raw(client, repo, readme)
                cut = "\n[... read README for the rest ...]" if len(text) > README_CHARS else ""
                lines.append(f"\n## {readme}\n\n{text[:README_CHARS]}{cut}")
        shown = [(p, size) for p, size in files if not DULL.search(p)] or files
        lines.append(f"\n## Files ({len(files):,})\n")
        lines += [f"{path}  {_size(size)}" for path, size in shown[:MOST_FILES]]
        left = len(files) - min(len(shown), MOST_FILES)
        if left > 0 or tree.get("truncated"):
            lines.append(f"[{left:,} more not shown: pass path to list one folder]")
        return "\n".join(lines)

    async def _read(self, client: httpx.AsyncClient, repo: str, args: GitHubInput) -> str:
        path = args.path.strip().strip("/")
        if not path or ".." in path.split("/"):
            raise ToolError("Give the file's path in the repository, as repo listed it.")
        lines = (await _raw(client, repo, path)).splitlines()
        if args.offset > max(1, len(lines)):
            raise ToolError(f"{path} has {len(lines)} lines.")
        shown: list[str] = []
        size = 0
        for number, line in enumerate(lines[args.offset - 1 :], args.offset):
            size += len(line) + 8
            if len(shown) >= FILE_LINES or size > FILE_CHARS:
                break
            shown.append(f"{number:>5}  {line[:2_000]}")
        end = args.offset + len(shown) - 1
        note = f"\n[lines {args.offset}-{end} of {len(lines)}]" if end < len(lines) else ""
        return f"https://github.com/{repo}/blob/HEAD/{path}\n\n" + "\n".join(shown) + note


async def _json(
    client: httpx.AsyncClient, url: str, params: dict[str, str] | None = None
) -> dict[str, Any]:
    try:
        reply = await client.get(url, params=params)
    except httpx.HTTPError as exc:
        raise ToolError(f"GitHub couldn't be reached: {exc or type(exc).__name__}") from exc
    if reply.status_code in (403, 429) and reply.headers.get("x-ratelimit-remaining") == "0":
        raise ToolError(
            f"GitHub's limit for requests without an account is used up{_until(reply)}. Until "
            "then, read a file whose path you know with action read, which isn't limited, or "
            "use WebFetch on the repository's page."
        )
    if reply.status_code == 404:
        raise ToolError("GitHub has no such public repository. Check the name, or search for it.")
    if reply.status_code == 422:
        raise ToolError("GitHub didn't understand that search. Use plain words.")
    if reply.is_error:
        raise ToolError(f"GitHub answered with HTTP {reply.status_code}.")
    try:
        data = reply.json()
    except ValueError as exc:
        raise ToolError("GitHub's answer couldn't be read.") from exc
    return data if isinstance(data, dict) else {}


async def _raw(client: httpx.AsyncClient, repo: str, path: str) -> str:
    try:
        async with client.stream("GET", f"{RAW}/{repo}/HEAD/{quote(path)}") as reply:
            if reply.status_code == 404:
                raise ToolError(f"{repo} has no file {path}. List its files with action repo.")
            if reply.is_error:
                raise ToolError(f"GitHub answered with HTTP {reply.status_code}.")
            data = bytearray()
            async for chunk in reply.aiter_bytes():
                data += chunk
                if len(data) > MAX_BYTES:
                    break
    except httpx.HTTPError as exc:
        raise ToolError(f"GitHub couldn't be reached: {exc or type(exc).__name__}") from exc
    if b"\0" in data[:8_000]:
        raise ToolError(f"{path} isn't text.")
    return bytes(data[:MAX_BYTES]).decode("utf-8", "replace")


def _about(item: dict[str, Any]) -> str:
    """Whether a repository is used and looked after, on one line."""
    parts = [f"{int(item.get('stargazers_count') or 0):,} stars"]
    if item.get("language"):
        parts.append(str(item["language"]))
    if item.get("pushed_at"):
        parts.append(f"last pushed {str(item['pushed_at'])[:10]}")
    licence = item.get("license")
    if isinstance(licence, dict) and licence.get("spdx_id") not in (None, "NOASSERTION"):
        parts.append(str(licence["spdx_id"]))
    return " · ".join(parts)


def _until(reply: httpx.Response) -> str:
    reset = reply.headers.get("x-ratelimit-reset", "")
    if not reset.isdigit() or int(reset) < time.time():
        return ""
    return f" until {datetime.fromtimestamp(int(reset), UTC):%H:%M} UTC"


def _size(size: int) -> str:
    return f"{size:,} B" if size < 1_000 else f"{size / 1_000:,.0f} kB"
