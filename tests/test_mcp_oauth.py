"""Signing in to MCP servers (mcp/oauth.py, mcp/tokens.py), against the real HTTP servers in
fake_oauth_server.py: discovery, the browser's round trip, refreshes, and what's refused."""

import asyncio
import json
import os
import stat
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fake_oauth_server import FakeOAuth, query_of
from test_activity import environment
from test_server import AUTH, Server
from typer.testing import CliRunner

from zwans.cli import mcp_check
from zwans.cli.app import app
from zwans.config import Config, McpOAuthConfig, McpServerConfig
from zwans.executor.local import LocalExecutor
from zwans.mcp import oauth
from zwans.mcp.client import HttpConnection, McpError
from zwans.mcp.oauth import (
    Authorizer,
    Login,
    LoginError,
    SignInNeeded,
    challenge,
    checked_url,
    covers,
    may_hold_token,
    sign_out,
)
from zwans.mcp.tokens import Saved, TokenStore, private_rules
from zwans.mcp.tools import McpServers
from zwans.policy.engine import Permissions
from zwans.policy.rules import Decision, Policy
from zwans.providers.fake import FakeProvider
from zwans.tools.base import ToolContext


@pytest.fixture
def fake() -> Iterator[FakeOAuth]:
    server = FakeOAuth()
    yield server
    server.close()


@pytest.fixture
def store(tmp_path: Path) -> TokenStore:
    return TokenStore(tmp_path / "home")


async def visit(page: str) -> httpx.Response:
    """What the person's browser does: opens the page, and is sent back to Zwans."""
    async with httpx.AsyncClient(follow_redirects=True) as browser:
        return await browser.get(page)


async def sign_in(
    fake: FakeOAuth, store: TokenStore, client: McpOAuthConfig | None = None, timeout: float = 5
) -> str:
    """The whole sign-in. Returns the page the browser was sent to."""
    login = Login("docs", fake.url, store, client=client)
    try:
        page = await login.begin()
        await visit(page)
        await login.finish(timeout)
        return page
    finally:
        await login.close()


def signed_in(fake: FakeOAuth, store: TokenStore) -> Saved:
    asyncio.run(sign_in(fake, store))
    saved = store.load(fake.url)
    assert saved is not None
    return saved


def connect(fake: FakeOAuth, store: TokenStore) -> HttpConnection:
    return HttpConnection("docs", fake.url, {}, auth=Authorizer("docs", fake.url, store))


async def echo(connection: HttpConnection, text: str, tool: str = "echo") -> str:
    result = await connection.call_tool(tool, {"text": text}, timeout=10)
    return str(result["content"][0]["text"])


def refreshes(fake: FakeOAuth) -> int:
    return sum(form["grant_type"] == "refresh_token" for form in fake.traded)


# -- signing in


def test_a_sign_in_ends_with_calls_that_work(fake: FakeOAuth, store: TokenStore) -> None:
    async def go() -> str:
        before = connect(fake, store)
        with pytest.raises(SignInNeeded, match=r"^docs needs you to sign in\. Run: zwans mcp"):
            await before.start()
        await before.close()
        await sign_in(fake, store)
        connection = connect(fake, store)
        await connection.start()
        try:
            return await echo(connection, "hello")
        finally:
            await connection.close()

    assert asyncio.run(go()) == "hello"
    [asked] = fake.asked
    assert asked["code_challenge_method"] == "S256" and len(asked["state"]) > 30
    assert asked["resource"] == fake.url and asked["scope"] == "files:read"
    assert asked["redirect_uri"].startswith("http://127.0.0.1:")
    [traded] = fake.traded
    assert traded["resource"] == fake.url and traded["redirect_uri"] == asked["redirect_uri"]
    [client] = fake.registered.values()
    assert client["application_type"] == "native"
    assert client["token_endpoint_auth_method"] == "none"
    assert "refresh_token" in client["grant_types"]
    # No token ever went in an address, and the MCP server's own port saw only access tokens.
    assert not any("access-" in path or "refresh-" in path for _, path, _ in fake.requests)


def test_without_a_pointer_the_well_known_addresses_are_tried(
    fake: FakeOAuth, store: TokenStore
) -> None:
    fake.points_to_metadata = False
    fake.scope = ""
    fake.openid = True

    signed_in(fake, store)

    paths = [path.split("?")[0] for _, path, _ in fake.requests]
    assert paths[1:4] == [
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-authorization-server",
        "/.well-known/openid-configuration",
    ]
    assert fake.asked[0]["scope"] == "files:read files:list"  # what the metadata lists


def test_an_issuer_with_a_path_is_looked_up_in_the_specs_order(store: TokenStore) -> None:
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if "oauth-protected-resource" in request.url.path:
            about = {
                "resource": "https://mcp.example",
                "authorization_servers": ["https://auth.example/tenant1"],
            }
            return httpx.Response(200, json=about) if request.url.path.count("/") == 2 else NONE
        return httpx.Response(401) if request.url.host == "mcp.example" else NONE

    NONE = httpx.Response(404)
    with pytest.raises(LoginError, match="has no metadata"):
        begin("https://mcp.example/a/mcp", store, answer)
    assert seen == [
        "https://mcp.example/a/mcp",
        "https://mcp.example/.well-known/oauth-protected-resource/a/mcp",
        "https://mcp.example/.well-known/oauth-protected-resource",
        "https://auth.example/.well-known/oauth-authorization-server/tenant1",
        "https://auth.example/.well-known/openid-configuration/tenant1",
        "https://auth.example/tenant1/.well-known/openid-configuration",
    ]


def begin(url: str, store: TokenStore, answer: Any, client: McpOAuthConfig | None = None) -> str:
    async def go() -> str:
        login = Login("docs", url, store, client=client, transport=httpx.MockTransport(answer))
        try:
            return await login.begin()
        finally:
            await login.close()

    return asyncio.run(go())


def test_the_wrong_state_changes_nothing_and_the_right_one_still_works(
    fake: FakeOAuth, store: TokenStore
) -> None:
    async def go() -> None:
        login = Login("docs", fake.url, store)
        try:
            page = await login.begin()
            back = query_of(page)["redirect_uri"]
            for query in ("code=stolen&state=wrong", "code=stolen", "", "code=a&state=é"):
                forged = await visit(f"{back}?{query}")
                assert forged.status_code == 400 and "stolen" not in forged.text
            twice = f"{back}?code=a&code=b&state={query_of(page)['state']}"
            assert (await visit(twice)).status_code == 400
            assert (await visit(back.replace("/callback", "/favicon.ico"))).status_code == 404
            assert fake.traded == []
            assert (await visit(page)).status_code == 200
            await login.finish(5)
        finally:
            await login.close()

    asyncio.run(go())
    assert [form["grant_type"] for form in fake.traded] == ["authorization_code"]


def test_a_service_that_sends_back_the_wrong_state_never_gets_the_code_used(
    fake: FakeOAuth, store: TokenStore
) -> None:
    fake.answer = {"state": "wrong"}
    with pytest.raises(LoginError, match="Nobody signed in"):
        asyncio.run(sign_in(fake, store, timeout=0.2))
    assert fake.traded == [] and store.load(fake.url) is None


def test_saying_no_is_reported(fake: FakeOAuth, store: TokenStore) -> None:
    fake.deny = True
    with pytest.raises(LoginError, match=r"You weren't signed in \(access_denied\)"):
        asyncio.run(sign_in(fake, store))
    assert store.load(fake.url) is None


@pytest.mark.parametrize("error", [None, "access_denied"])
@pytest.mark.parametrize("issuer", ["https://honest.example", None])
def test_an_answer_from_another_issuer_isnt_used(
    fake: FakeOAuth, store: TokenStore, issuer: str | None, error: str | None
) -> None:
    fake.answer = {"iss": issuer, **({"error": error} if error else {})}
    with pytest.raises(LoginError, match="came from another sign-in service") as raised:
        asyncio.run(sign_in(fake, store))
    assert "access_denied" not in str(raised.value)
    assert fake.traded == []


def test_an_issuer_may_be_left_out_by_a_service_that_never_promised_it(
    fake: FakeOAuth, store: TokenStore
) -> None:
    fake.service = {"authorization_response_iss_parameter_supported": None}
    fake.answer = {"iss": None}
    assert signed_in(fake, store).usable


# -- metadata that can't be trusted


@pytest.mark.parametrize(
    ("about", "service", "why"),
    [
        ({"resource": "https://honest.example/mcp"}, {}, "is about another server"),
        ({"resource": None}, {}, "isn't an http"),
        ({"authorization_servers": []}, {}, "doesn't say who signs people in"),
        ({"authorization_servers": ["file:///etc/passwd"]}, {}, "isn't an http"),
        ({"authorization_servers": ["http://auth.example"]}, {}, "isn't HTTPS"),
        ({}, {"issuer": "https://honest.example"}, "says it's another one"),
        ({}, {"code_challenge_methods_supported": None}, "doesn't support PKCE"),
        ({}, {"code_challenge_methods_supported": ["plain"]}, "doesn't support PKCE"),
        ({}, {"authorization_endpoint": "javascript:alert(1)"}, "isn't an http"),
        ({}, {"authorization_endpoint": "http://auth.example/authorize"}, "isn't HTTPS"),
        ({}, {"authorization_endpoint": 'https://a.example/"$(id)"'}, "isn't an http"),
        ({}, {"token_endpoint": "http://auth.example/token"}, "isn't HTTPS"),
        ({}, {"token_endpoint": "https://user@auth.example/token"}, "isn't an address"),
        ({}, {"registration_endpoint": None}, "doesn't let apps register themselves"),
        (
            {},
            {"registration_endpoint": None, "client_id_metadata_document_supported": True},
            "Zwans doesn't publish one",
        ),
    ],
)
def test_metadata_that_isnt_right_stops_the_sign_in(
    fake: FakeOAuth,
    store: TokenStore,
    about: dict[str, Any],
    service: dict[str, Any],
    why: str,
) -> None:
    fake.about, fake.service = about, service
    with pytest.raises(LoginError, match=why):
        asyncio.run(sign_in(fake, store))
    assert fake.asked == [] and fake.traded == []


def test_a_server_elsewhere_cant_point_at_this_machine_or_its_network() -> None:
    remote = "https://mcp.example/mcp"
    for url in ("http://127.0.0.1:8000/x", "https://localhost/x", "https://192.168.1.1/x"):
        with pytest.raises(LoginError, match="on this machine or its network"):
            checked_url(url, "It", remote)
    assert checked_url("https://auth.example/x", "It", remote) == "https://auth.example/x"
    assert checked_url("http://127.0.0.1:1/x", "It", "http://localhost:2/mcp")
    odd: tuple[object, ...] = (
        "https://a b/",
        "https://a/\x1b[2J",
        "https:///x",
        "https://a:99999/",
        7,
        "x",
    )
    for value in odd:
        with pytest.raises(LoginError):
            checked_url(value, "It", remote)


def test_only_https_and_this_machine_may_be_sent_a_token(store: TokenStore) -> None:
    assert may_hold_token("https://x.example/mcp") and may_hold_token("http://[::1]:80/mcp")
    assert not may_hold_token("http://x.example/mcp")
    assert not may_hold_token("http://127.0.0.1.x.example/mcp")
    with pytest.raises(LoginError, match="isn't HTTPS"):
        begin("http://x.example/mcp", store, lambda request: httpx.Response(401))
    servers = McpServers(
        {"plain": McpServerConfig(url="http://x.example/mcp")}, Path(), {}, Path(), store
    )
    connection = servers._connection("plain", servers.servers["plain"])
    assert isinstance(connection, HttpConnection) and connection.auth is None


def test_metadata_may_describe_the_whole_site_but_no_other() -> None:
    assert covers("https://a.example", "https://a.example/mcp")
    assert covers("https://A.example:443/mcp/", "https://a.example/mcp")
    assert not covers("https://a.example/mc", "https://a.example/mcp")
    assert not covers("https://a.example/mcp/other", "https://a.example/mcp")
    assert not covers("http://a.example/mcp", "https://a.example/mcp")
    assert not covers("https://a.example.evil.example/", "https://a.example/mcp")


def test_the_bearer_challenge_is_found_among_others() -> None:
    def said(*headers: str) -> dict[str, str]:
        pairs = [("WWW-Authenticate", header) for header in headers]
        return challenge(httpx.Response(401, headers=pairs))

    assert said('Bearer realm="a, b", scope="x y"') == {"realm": "a, b", "scope": "x y"}
    assert said('Basic realm="x", Bearer error=invalid_token, scope="a \\"b"') == {
        "error": "invalid_token",
        "scope": 'a "b',
    }
    assert said("Negotiate abc==", 'bearer scope="x"') == {"scope": "x"}
    assert said("Bearer") == {} and said() == {} and said('Digest scope="x"') == {}
    started = time.monotonic()
    said("Bearer " + "a=" * 4000 + '"' + "\\" * 60_000)
    assert time.monotonic() - started < 1


# -- a client of your own


def test_a_client_from_the_config_is_used_and_only_with_its_issuer(
    fake: FakeOAuth, store: TokenStore
) -> None:
    fake.secrets["mine"] = "s3cret/+"
    fake.service = {"registration_endpoint": None}
    mine = McpOAuthConfig(client_id="mine", client_secret="s3cret/+")

    with pytest.raises(LoginError, match=f'add issuer = "{fake.issuer}"'):
        asyncio.run(sign_in(fake, store, mine))
    other = mine.model_copy(update={"issuer": "https://other.example"})
    with pytest.raises(LoginError, match=r"registered with https://other\.example"):
        asyncio.run(sign_in(fake, store, other))
    assert fake.traded == []

    asyncio.run(sign_in(fake, store, mine.model_copy(update={"issuer": fake.issuer})))
    assert fake.registered == {} and fake.asked[0]["client_id"] == "mine"
    assert "client_secret" not in fake.traded[0]  # it went in the header


# -- using and refreshing the token


def test_an_expired_token_is_refreshed_and_the_new_refresh_token_kept(
    fake: FakeOAuth, store: TokenStore
) -> None:
    first = signed_in(fake, store)

    async def go() -> list[str]:
        connection = connect(fake, store)
        await connection.start()
        said = []
        for text in ("one", "two"):
            fake.expire()  # refused with a 401, before its time was up
            said.append(await echo(connection, text))
        await connection.close()
        return said

    assert asyncio.run(go()) == ["one", "two"]
    last = store.load(fake.url)
    assert last is not None and refreshes(fake) == 2
    assert len({first.refresh_token, fake.traded[2]["refresh_token"], last.refresh_token}) == 3
    assert all(form["resource"] == fake.url for form in fake.traded)


def test_a_token_past_its_time_is_refreshed_before_its_used(
    fake: FakeOAuth, store: TokenStore
) -> None:
    fake.lasts, fake.rotates = 1, False  # and no new refresh token comes: the old one stays
    before = signed_in(fake, store)
    fake.lasts = 3600

    async def go() -> None:
        connection = connect(fake, store)
        await connection.start()
        await connection.close()

    seen = len(fake.requests)
    asyncio.run(go())
    assert fake.requests[seen][1] == "/token"
    after = store.load(fake.url)
    assert after is not None and after.refresh_token == before.refresh_token
    assert after.access_token != before.access_token


def test_calls_that_race_on_an_expired_token_refresh_it_once(
    fake: FakeOAuth, store: TokenStore
) -> None:
    signed_in(fake, store)

    async def go() -> list[str]:
        # Two sessions, each with its own connection, and several calls at once in each. A
        # refresh token used twice would end the sign-in.
        pair = [connect(fake, store), connect(fake, store)]
        for connection in pair:
            await connection.start()
        fake.expire()
        said = await asyncio.gather(*(echo(pair[n % 2], str(n)) for n in range(6)))
        for connection in pair:
            await connection.close()
        return said

    assert asyncio.run(go()) == [str(n) for n in range(6)]
    assert refreshes(fake) == 1


def test_a_refresh_outlives_the_call_that_was_stopped(fake: FakeOAuth, store: TokenStore) -> None:
    before = signed_in(fake, store)
    fake.expire()

    async def go() -> None:
        connection = connect(fake, store)
        assert connection.auth is not None
        renewing = asyncio.create_task(connection.auth.renew(before.access_token))
        await asyncio.sleep(0)
        renewing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await renewing
        await connection.close()

    asyncio.run(go())
    after = store.load(fake.url)
    assert after is not None and after.refresh_token in fake.refreshes


def test_a_refresh_token_that_no_longer_works_asks_for_a_sign_in(
    fake: FakeOAuth, store: TokenStore
) -> None:
    signed_in(fake, store)
    fake.expire()
    fake.refreshes.clear()

    async def go() -> None:
        connection = connect(fake, store)
        for _ in range(2):
            with pytest.raises(SignInNeeded):
                await connection.start()
        assert connection.auth is not None and connection.auth.state() == "needed"
        await connection.close()

    asyncio.run(go())
    assert refreshes(fake) == 1  # it isn't tried again
    asyncio.run(sign_in(fake, store))


def test_a_service_that_is_down_doesnt_lose_the_sign_in(fake: FakeOAuth, store: TokenStore) -> None:
    before = signed_in(fake, store)
    fake.expire()
    fake.token_status = 503

    async def go() -> None:
        connection = connect(fake, store)
        with pytest.raises(McpError, match=r"couldn't refresh the sign-in \(server_error\)") as e:
            await connection.start()
        assert not isinstance(e.value, SignInNeeded)
        fake.token_status = 0
        await connection.start()
        await connection.close()

    asyncio.run(go())
    assert before.refresh_token in fake.spent


def test_a_call_that_needs_more_access_says_so_and_the_next_sign_in_asks_for_it(
    fake: FakeOAuth, store: TokenStore
) -> None:
    signed_in(fake, store)

    async def publish() -> str:
        connection = connect(fake, store)
        await connection.start()
        try:
            return await echo(connection, "", tool="publish")
        finally:
            await connection.close()

    with pytest.raises(SignInNeeded, match=r"docs needs more access \(files:write\)\. Run: zwans"):
        asyncio.run(publish())
    asyncio.run(sign_in(fake, store))
    assert fake.asked[-1]["scope"] == "files:read files:write"  # and keeps what it had
    assert asyncio.run(publish()) == "published"


def test_a_redirect_is_never_followed_with_the_token(fake: FakeOAuth, store: TokenStore) -> None:
    signed_in(fake, store)
    elsewhere = FakeOAuth()
    elsewhere.open = True
    fake.redirect_to = elsewhere.url

    async def go() -> None:
        connection = connect(fake, store)
        with pytest.raises(McpError, match="redirects to"):
            await connection.start()
        await connection.close()

    try:
        asyncio.run(go())
        assert elsewhere.requests == []
    finally:
        elsewhere.close()


def test_a_token_goes_only_to_the_exact_address_it_was_made_for(
    fake: FakeOAuth, store: TokenStore
) -> None:
    token = signed_in(fake, store).access_token
    elsewhere = FakeOAuth()

    async def go() -> None:
        for url in (elsewhere.url, fake.url + "/", fake.url + "?a=b"):
            connection = HttpConnection("docs", url, {}, auth=Authorizer("docs", url, store))
            with pytest.raises(SignInNeeded):
                await connection.start()
            await connection.close()

    seen = len(fake.requests)
    try:
        asyncio.run(go())
        sent = [headers for _, _, headers in elsewhere.requests + fake.requests[seen:]]
        assert len(sent) == 3 and token not in str(sent)
    finally:
        elsewhere.close()


def test_a_server_that_repeats_the_token_doesnt_put_it_in_the_conversation(
    fake: FakeOAuth, store: TokenStore
) -> None:
    token = signed_in(fake, store).access_token

    async def go() -> str:
        connection = connect(fake, store)
        await connection.start()
        try:
            return await echo(connection, "", tool="headers")
        finally:
            await connection.close()

    said = asyncio.run(go())
    assert "Bearer [token]" in said and token not in said


def test_a_server_that_needs_no_sign_in_is_asked_as_before(
    fake: FakeOAuth, store: TokenStore
) -> None:
    fake.open = True

    async def go() -> str:
        connection = connect(fake, store)
        await connection.start()
        assert connection.auth is not None and connection.auth.state() is None
        try:
            return await echo(connection, "hi")
        finally:
            await connection.close()

    assert asyncio.run(go()) == "hi"
    assert [path for _, path, _ in fake.requests] == ["/mcp"] * 3
    assert not any("authorization" in headers for _, _, headers in fake.requests)
    assert not store.folder.exists()
    with pytest.raises(LoginError, match="doesn't ask for a sign-in"):
        asyncio.run(sign_in(fake, store))


def test_signing_out_forgets_it_here_and_there(fake: FakeOAuth, store: TokenStore) -> None:
    saved = signed_in(fake, store)

    async def go() -> None:
        connection = connect(fake, store)
        await connection.start()
        await sign_out(saved, store)
        with pytest.raises(SignInNeeded):  # a session that's open can't go on either
            await echo(connection, "hi")
        await connection.close()

    asyncio.run(go())
    assert store.load(fake.url) is None and list(store.folder.glob("*.json")) == []
    assert fake.revoked == [saved.refresh_token]


# -- the file


def test_the_file_is_private_and_says_which_server_its_for(
    fake: FakeOAuth, store: TokenStore
) -> None:
    saved = signed_in(fake, store)
    [path] = store.folder.glob("*.json")
    assert not list(store.folder.glob("*.tmp"))
    if sys.platform != "win32":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(store.folder.stat().st_mode) == 0o700
    assert saved.access_token not in repr(saved) and saved.refresh_token not in repr(saved)
    assert saved.access_token not in str(os.environ)
    # A file moved to another server's place isn't that server's.
    other = "https://other.example/mcp"
    store._path(other).write_bytes(path.read_bytes())
    assert store.load(other) is None
    path.write_text("{broken", "utf-8")
    assert store.load(fake.url) is None


def test_the_agents_tools_cant_read_it(tmp_path: Path) -> None:
    home = tmp_path / "me" / ".zwans"
    secret = home / "mcp-auth" / "a.json"
    secret.parent.mkdir(parents=True)
    secret.write_text("{}", "utf-8")

    class Tool:
        def __init__(self, name: str) -> None:
            self.name = name
            self.read_only = name in ("Read", "Grep")

    def verdicts(workspace: Path, path: str) -> list[Decision]:
        policy = Policy(mode="auto")
        policy.rules[Decision.DENY] += private_rules(home, workspace)
        executor = LocalExecutor(workspace)
        permissions = Permissions(policy, inside=executor.contains, relative=executor.relative)
        checks: list[tuple[str, dict[str, Any]]] = [
            ("Read", {"path": path}),
            ("Grep", {"path": path}),
            ("Edit", {"path": path}),
            ("Bash", {"command": f"cat {path}"}),
            ("Bash", {"command": f"cp -r {path} out"}),
        ]
        return [permissions.check(Tool(name), args).decision for name, args in checks]

    for workspace in (tmp_path / "me", home, home / "mcp-auth"):
        path = secret.relative_to(workspace).as_posix()
        assert verdicts(workspace, path) == [Decision.DENY] * 5
    # From a project elsewhere, a command that names it. (The file tools can't leave there.)
    project = tmp_path / "project"
    project.mkdir()
    for named in (secret.as_posix(), "~/.zwans/mcp-auth/a.json", "~/.zwans/mcp-auth/*"):
        assert verdicts(project, named)[3:] == [Decision.DENY] * 2
    # Nothing else is refused, there or in a workspace that holds the folder.
    for workspace in (project, tmp_path / "me"):
        assert Decision.DENY not in verdicts(workspace, "notes.txt")
        assert Decision.DENY not in verdicts(workspace, "src/mcp-auth/notes.txt")
    race = home / "races" / "1" / "a"
    race.mkdir(parents=True)
    assert verdicts(race, "../../../mcp-auth/a.json")[3:] == [Decision.DENY] * 2


# -- the command line


@pytest.fixture
def home(tmp_path: Path, fake: FakeOAuth, monkeypatch: pytest.MonkeyPatch) -> Path:
    config = tmp_path / "config.toml"
    config.write_text(f'[mcp_servers.docs]\nurl = "{fake.url}"\n', "utf-8")
    monkeypatch.setenv("ZWANS_CONFIG", str(config))
    monkeypatch.setenv("ZWANS_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    return tmp_path / "home"


def browse(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stand in for a browser that holds up whoever opened it until the page has loaded, as
    one in a terminal does."""
    opened: list[str] = []

    def open_page(page: str) -> bool:
        opened.append(page)
        asyncio.run(visit(page))
        return True

    monkeypatch.setattr("webbrowser.open", open_page)
    monkeypatch.setattr(mcp_check, "can_prompt", lambda: True)
    return opened


def test_login_check_and_logout_from_the_command_line(
    home: Path, fake: FakeOAuth, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = browse(monkeypatch)
    run = CliRunner().invoke

    before = run(app, ["mcp"])
    assert before.exit_code == 1 and opened == []  # it says what to do, and does nothing
    assert "docs: sign in\n  Run: zwans mcp login docs\n" in before.output
    assert "401" not in before.output

    done = run(app, ["mcp", "login", "docs"])
    assert done.exit_code == 0, done.output
    assert "Signed in to docs." in done.output and len(opened) == 1

    after = run(app, ["mcp"])
    assert after.exit_code == 0
    assert "docs: ready, 3 tools, 2 that can change things, signed in" in after.output

    out = run(app, ["mcp", "logout", "docs"])
    assert out.output == "Signed out of docs.\n"
    assert "weren't signed in" in run(app, ["mcp", "logout", "docs"]).output
    said = before.output + done.output + after.output + out.output
    assert not any(token in said for token in [*fake.spent, *fake.tokens, *fake.refreshes])


def test_logout_finds_a_sign_in_whose_address_has_changed(
    home: Path, fake: FakeOAuth, tmp_path: Path
) -> None:
    signed_in(fake, TokenStore(home))
    (tmp_path / "config.toml").write_text("", "utf-8")
    assert "Signed out" in CliRunner().invoke(app, ["mcp", "logout", "docs"]).output
    unknown = CliRunner().invoke(app, ["mcp", "logout", "docs"])
    assert unknown.exit_code == 2 and "no MCP server named docs" in unknown.output


def test_only_a_person_at_a_terminal_can_sign_in(
    home: Path, fake: FakeOAuth, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = browse(monkeypatch)
    monkeypatch.setattr(mcp_check, "can_prompt", lambda: False)
    refused = CliRunner().invoke(app, ["mcp", "login", "docs"])
    assert refused.exit_code == 2 and "in a terminal yourself" in refused.output
    assert opened == [] and fake.requests == []


def test_login_says_what_cant_be_signed_in_to(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    browse(monkeypatch)
    (tmp_path / "config.toml").write_text(
        '[mcp_servers.program]\ncommand = "x"\n[mcp_servers.keyed]\nurl = "https://x.example"\n'
        'headers = { authorization = "Bearer x" }\n',
        "utf-8",
    )
    for name, why in (
        ("program", "nothing to sign in to"),
        ("keyed", "has an Authorization header"),
        ("nope", "it has: program, keyed"),
    ):
        result = CliRunner().invoke(app, ["mcp", "login", name])
        assert result.exit_code == 2 and why in result.output


def test_oauth_settings_need_a_url() -> None:
    with pytest.raises(ValueError, match="oauth is for a server with a url"):
        McpServerConfig(command="x", oauth=McpOAuthConfig(client_id="a"))


# -- a session, and the web UI


def test_the_web_ui_signs_in_and_the_session_gets_the_tools(
    fake: FakeOAuth, tmp_path: Path
) -> None:
    server = Server(tmp_path, mcp_servers={"docs": McpServerConfig(url=fake.url)})
    client = server.client

    def post(path: str) -> Any:
        where = f"/api/sessions/{session}/mcp/login{path}"
        return client.post(where, json={"server": "docs"}, headers=AUTH)

    with client:
        session = server.new_session(FakeProvider([]))
        status = client.get(f"/api/sessions/{session}", headers=AUTH).json()
        [warning] = status["warnings"]
        assert warning.endswith("zwans mcp login docs, or use Sign in under Activity.")
        assert environment(server, session)["mcp"][0]["sign_in"] == "needed"
        assert fake.asked == []  # opening the session opened no browser
        bare = client.post(f"/api/sessions/{session}/mcp/login", json={"server": "docs"})
        assert bare.status_code == 401

        fake.deny = True
        asyncio.run(visit(post("").json()["url"]))
        denied = post("/done")
        assert denied.status_code == 502 and "access_denied" in denied.json()["detail"]

        fake.deny = False
        asyncio.run(visit(post("").json()["url"]))
        assert post("/done").status_code == 200
        found = environment(server, session)
        [docs] = found["mcp"]
        assert docs["started"] and docs["sign_in"] == "signed_in" and "echo" in docs["tools"]
        assert "mcp__docs__echo" in [tool["name"] for tool in found["tools"]]
        status = client.get(f"/api/sessions/{session}", headers=AUTH).json()
        assert status["warnings"] == []

    kept = b"".join(
        path.read_bytes()
        for path in (tmp_path / "home").rglob("*")
        if path.is_file() and path.parent.name != "mcp-auth"
    )
    assert not any(token.encode() in kept for token in [*fake.tokens, *fake.refreshes])


def test_a_session_that_opened_before_a_sign_in_elsewhere_only_starts_the_server(
    fake: FakeOAuth, tmp_path: Path
) -> None:
    server = Server(tmp_path, mcp_servers={"docs": McpServerConfig(url=fake.url)})
    with server.client:
        session = server.new_session(FakeProvider([]))
        signed_in(fake, TokenStore(tmp_path / "home"))
        answer = server.client.post(
            f"/api/sessions/{session}/mcp/login", json={"server": "docs"}, headers=AUTH
        )
        assert answer.json() == {"url": None}
        assert environment(server, session)["mcp"][0]["started"] is True


def test_a_tool_call_that_needs_a_sign_in_tells_the_model_what_to_say(
    fake: FakeOAuth, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(*args: object) -> bool:
        raise AssertionError("a session opened a browser")

    monkeypatch.setattr("webbrowser.open", never)
    store = TokenStore(tmp_path / "home")
    saved = signed_in(fake, store)
    config = Config(home=tmp_path / "home", mcp_servers={"docs": McpServerConfig(url=fake.url)})

    async def go() -> str:
        servers = McpServers(config.mcp_servers, tmp_path, {}, tmp_path, store)
        tools, problems = await servers.start()
        assert problems == []
        store.delete(saved.url)
        try:
            ctx = ToolContext(executor=LocalExecutor(tmp_path))
            await tools[0].run(tools[0].input_model.model_validate({"text": "x"}), ctx)
        except Exception as exc:
            return str(exc)
        finally:
            await servers.close()
        return ""

    assert asyncio.run(go()) == "docs needs you to sign in. Run: zwans mcp login docs"


def test_a_token_reply_zwans_cant_use_isnt_kept(
    fake: FakeOAuth, store: TokenStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def bad(*args: Any, **kwargs: Any) -> tuple[int, dict[str, Any]]:
        return 200, {"access_token": "secret\r\nX-Evil: 1", "token_type": "Bearer"}

    async def go() -> None:
        login = Login("docs", fake.url, store)
        await visit(await login.begin())
        monkeypatch.setattr(oauth, "_send", bad)
        try:
            await login.finish(5)
        finally:
            await login.close()

    with pytest.raises(LoginError, match="didn't send a token Zwans can use") as raised:
        asyncio.run(go())
    assert "secret" not in str(raised.value) and store.load(fake.url) is None
    assert json.dumps(fake.asked)  # it got that far
