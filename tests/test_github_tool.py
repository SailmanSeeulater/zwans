"""The GitHub tool, against a stand-in for GitHub."""

import asyncio
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from zwans.executor.local import LocalExecutor
from zwans.tools.base import ToolContext, ToolError
from zwans.tools.github import GitHubInput, GitHubTool

REPO = {
    "full_name": "acme/merge",
    "description": "Merges text",
    "stargazers_count": 4321,
    "language": "Python",
    "pushed_at": "2026-11-30T10:00:00Z",
    "license": {"spdx_id": "MIT"},
}
TREE = {
    "tree": [
        {"path": "README.md", "type": "blob", "size": 40},
        {"path": "src", "type": "tree"},
        {"path": "src/merge.py", "type": "blob", "size": 2400},
        {"path": "vendor/big.js", "type": "blob", "size": 999_000},
    ]
}


def call(answer: Any, **args: Any) -> tuple[str, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        reply: httpx.Response = answer(request)
        return reply

    tool = GitHubTool(httpx.MockTransport(handle))
    ctx = ToolContext(executor=LocalExecutor(Path(".")))
    return asyncio.run(tool.run(GitHubInput(**args), ctx)).content, seen


def github(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/search/repositories":
        return httpx.Response(200, json={"total_count": 1200, "items": [REPO]})
    if path == "/repos/acme/merge":
        return httpx.Response(200, json=REPO)
    if path == "/repos/acme/merge/git/trees/HEAD":
        return httpx.Response(200, json=TREE)
    if path == "/acme/merge/HEAD/README.md":
        return httpx.Response(200, text="# Merge\nHow it works.")
    if path == "/acme/merge/HEAD/src/merge.py":
        return httpx.Response(200, text="\n".join(f"line {n}" for n in range(1, 1001)))
    if path == "/acme/merge/HEAD/logo.png":
        return httpx.Response(200, content=b"\x89PNG\0\0")
    return httpx.Response(404)


def test_a_search_says_whats_used_and_looked_after() -> None:
    said, seen = call(github, action="search", query="crdt text", count=3)
    assert "1,200 repositories" in said
    assert "acme/merge  4,321 stars · Python · last pushed 2026-11-30 · MIT" in said
    assert seen[0].url.params["per_page"] == "3"


def test_a_repository_shows_its_readme_and_the_files_worth_reading() -> None:
    said, _ = call(github, action="repo", repo="https://github.com/acme/merge")
    assert "How it works." in said and "src/merge.py  2 kB" in said
    assert "vendor/big.js" not in said and "1 more not shown" in said
    inside, _ = call(github, action="repo", repo="acme/merge", path="vendor")
    assert "vendor/big.js" in inside and "How it works." not in inside


def test_a_file_is_read_in_parts_with_its_address() -> None:
    said, _ = call(github, action="read", repo="acme/merge", path="src/merge.py")
    assert said.startswith("https://github.com/acme/merge/blob/HEAD/src/merge.py")
    assert "  400  line 400" in said and "[lines 1-400 of 1000]" in said
    rest, _ = call(github, action="read", repo="acme/merge", path="src/merge.py", offset=990)
    assert "line 1000" in rest and "[lines" not in rest


def test_it_never_sends_a_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    monkeypatch.setenv("GH_TOKEN", "secret")
    for args in ({"action": "search", "query": "x"}, {"action": "repo", "repo": "acme/merge"}):
        _, seen = call(github, **args)
        for request in seen:
            assert "authorization" not in request.headers and "secret" not in str(request.headers)


@pytest.mark.parametrize(
    ("args", "why"),
    [
        ({"action": "search"}, "needs a query"),
        ({"action": "repo", "repo": "merge"}, "owner/name"),
        ({"action": "repo", "repo": "../../etc/x"}, "owner/name"),
        ({"action": "read", "repo": "acme/merge"}, "file's path"),
        ({"action": "read", "repo": "acme/merge", "path": "../../other/x"}, "file's path"),
        ({"action": "read", "repo": "acme/merge", "path": "gone.py"}, "no file gone.py"),
        ({"action": "read", "repo": "acme/merge", "path": "logo.png"}, "isn't text"),
        ({"action": "repo", "repo": "acme/gone"}, "no such public repository"),
    ],
)
def test_what_goes_wrong_says_what_to_do(args: dict[str, Any], why: str) -> None:
    with pytest.raises(ToolError, match=why):
        call(github, **args)


def test_a_used_up_limit_says_until_when() -> None:
    headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(time.time()) + 600)}
    with pytest.raises(ToolError, match=r"used up until \d\d:\d\d UTC"):
        call(lambda r: httpx.Response(403, headers=headers), action="search", query="x")


def test_its_judged_by_the_host_it_asks() -> None:
    tool = GitHubTool()
    assert tool.host({"action": "search"}) == "api.github.com"
    assert tool.host({"action": "read"}) == "raw.githubusercontent.com"
