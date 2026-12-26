"""Signing in to an MCP server that needs it, as the MCP authorization spec has it (OAuth
2.1): https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization

`Login` is the sign-in itself, which only ever starts because the person asked, with `zwans
mcp login <name>` or the web UI's button:

1. Ask the server for something. Its 401 says where its metadata is, and the metadata says
   which authorization server signs people in (RFC 9728).
2. Read that one's own metadata (RFC 8414, or OpenID Connect discovery), which must name the
   issuer it was asked for and support PKCE.
3. Get a client ID: the one in the config, or one the authorization server makes on the spot
   (dynamic registration). The spec would try a client ID metadata document in between, a
   page about the app at an address of its own, and Zwans hosts none.
4. Send the person's browser there. It comes back to a port open on 127.0.0.1 for as long as
   the sign-in lasts, with a code to trade for tokens.

`Authorizer` then gives a connection its token, and refreshes it. It never opens a browser:
when only the person can help, it raises SignInNeeded, which says what to run.

Everything in the metadata comes from the server, so every address is checked before it's
used, and no redirect is followed. Errors carry only an OAuth error code, never a server's
own words, which could hold a token.
"""

import asyncio
import base64
import contextlib
import hashlib
import html
import ipaddress
import json
import re
import secrets
import shlex
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, quote, quote_plus, urlencode, urlsplit

import httpx

from zwans import __version__
from zwans.config import McpOAuthConfig
from zwans.mcp.client import McpError
from zwans.mcp.tokens import LockTimeout, Saved, TokenStore

LOGIN_TIMEOUT = 300.0  # seconds the person has to sign in
HTTP_TIMEOUT = 15.0
MAX_BYTES = 256 * 1024  # of a metadata document or a token reply
MAX_SCOPE = 2000  # characters

SAFE_URL = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+")
SCOPE = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]+")  # one scope, as RFC 6749 allows it
SECRET = re.compile(r"[\x21-\x7e]+")  # what can go in a header as it is
ERROR_CODE = re.compile(r"[A-Za-z0-9_.-]{1,64}")
WORD = r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
PARAMETER = re.compile(rf'({WORD})\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([^\s,"]+))')
SCHEME = re.compile(WORD)

type JsonObject = dict[str, Any]


class LoginError(McpError):
    """The sign-in can't be done; the message says why."""


class SignInNeeded(McpError):
    """Only the person can go on, by signing in."""

    def __init__(self, server: str, scope: str = "") -> None:
        needs = f"needs more access ({scope[:200]})" if scope else "needs you to sign in"
        super().__init__(f"{server} {needs}. Run: {login_command(server)}")


def login_command(server: str) -> str:
    return f"zwans mcp login {shlex.quote(server)}"


# -- addresses


def is_loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def may_hold_token(url: str) -> bool:
    """Whether a token may be sent to this address: over HTTPS, or to this machine."""
    try:
        parts = urlsplit(url)
        return parts.scheme == "https" or (parts.scheme == "http" and is_loopback(parts.hostname))
    except ValueError:
        return False


def checked_url(value: object, what: str, server: str) -> str:
    """An address from `server`'s metadata, once it's known to be safe to use: HTTPS, with
    nothing in it a browser or a shell could take for something else, and not one of this
    machine's or the local network's unless the MCP server is there too."""
    if not isinstance(value, str) or not SAFE_URL.fullmatch(value):
        raise LoginError(f"{what} isn't an http(s) address.")
    try:
        parts, ours = urlsplit(value), urlsplit(server)
        host, _ = parts.hostname, parts.port
    except ValueError:
        host = None
    if not host or parts.username is not None or parts.password is not None or parts.fragment:
        raise LoginError(f"{what} isn't an address Zwans will use.")
    if parts.scheme != "https" and not is_loopback(host):
        raise LoginError(f"{what} isn't HTTPS, so Zwans won't use it.")
    if _private(host) and not _private(ours.hostname):
        raise LoginError(f"{what} is on this machine or its network, and the server isn't.")
    return value


def _private(host: str | None) -> bool:
    if is_loopback(host):
        return True
    try:
        return not ipaddress.ip_address(host or "").is_global
    except ValueError:
        return False  # a name


def _origin(url: str) -> tuple[str, str | None, int | None]:
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or {"https": 443, "http": 80}.get(parts.scheme)


def canonical(url: str) -> str:
    """The server's address as `resource` names it: no fragment, and the scheme and host in
    lowercase."""
    parts = urlsplit(url)
    return parts._replace(
        scheme=parts.scheme.lower(), netloc=parts.netloc.lower(), fragment=""
    ).geturl()


def covers(resource: str, url: str) -> bool:
    """Whether metadata about `resource` is about the server at `url`: the same address, or
    one above it on the same origin, as when a site describes itself once at its root."""
    ours, theirs = urlsplit(url), urlsplit(resource)
    if _origin(url) != _origin(resource):
        return False
    if theirs.query and theirs.query != ours.query:
        return False
    above = theirs.path.rstrip("/")
    return ours.path.rstrip("/") == above or ours.path.startswith(above + "/")


# -- what a refusal says


def challenge(response: httpx.Response) -> dict[str, str]:
    """The parameters of a refusal's Bearer challenge, from its WWW-Authenticate headers."""
    for header in response.headers.get_list("www-authenticate"):
        scheme, position, found = "", 0, dict[str, str]()
        text = header[:8192]
        while position < len(text):
            if match := PARAMETER.match(text, position):
                if scheme == "bearer":
                    quoted, plain = match.group(2), match.group(3)
                    value = plain if quoted is None else re.sub(r"\\(.)", r"\1", quoted)
                    found.setdefault(match.group(1).lower(), value)
            elif match := SCHEME.match(text, position):
                if found or scheme == "bearer":
                    break  # another challenge starts
                scheme = match.group().lower()
            position = match.end() if match else position + 1
        if scheme == "bearer":
            return found
    return {}


def scopes(*texts: str) -> str:
    """Every scope in these lists, once each, without anything that isn't one."""
    names = [name for text in texts for name in text.split() if SCOPE.fullmatch(name)]
    kept = ""
    for name in dict.fromkeys(names):
        if len(kept) + len(name) < MAX_SCOPE:
            kept = f"{kept} {name}".strip()
    return kept


# -- requests to the authorization server


async def _fetch(client: httpx.AsyncClient, url: str) -> JsonObject | None:
    """A metadata document, or None when there isn't one there."""
    status, body = await _send(client, "GET", url)
    if status != 200:
        return None
    return body


async def _send(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    form: Mapping[str, str] | None = None,
    body: JsonObject | None = None,
    headers: Mapping[str, str] | None = None,
) -> tuple[int, JsonObject | None]:
    """The status, and the JSON object that came with it, if one did."""
    host = urlsplit(url).netloc
    try:
        async with client.stream(
            method,
            url,
            data=dict(form) if form is not None else None,
            json=body,
            headers={"Accept": "application/json", **(headers or {})},
        ) as response:
            data = b""
            async for chunk in response.aiter_bytes():
                data += chunk
                if len(data) > MAX_BYTES:
                    raise LoginError(f"{host} sent more than Zwans will read.")
            status = response.status_code
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise LoginError(f"Couldn't reach {host}: {str(exc) or type(exc).__name__}") from exc
    try:
        found = json.loads(data)
    except (ValueError, RecursionError):
        found = None
    return status, found if isinstance(found, dict) else None


def _http(transport: httpx.AsyncBaseTransport | None) -> httpx.AsyncClient:
    # Redirects aren't followed: one could take a code or a token to another site.
    return httpx.AsyncClient(transport=transport, timeout=HTTP_TIMEOUT, follow_redirects=False)


class TokenRefused(Exception):
    def __init__(self, code: str, final: bool) -> None:
        super().__init__(code)
        self.code = code
        self.final = final  # asking again won't help


async def _ask_for_tokens(
    client: httpx.AsyncClient, saved: Saved, form: Mapping[str, str]
) -> Saved:
    """Trade a code or a refresh token for new tokens. Returns `saved` with them in it."""
    status, reply = await _send(
        client,
        "POST",
        saved.token_endpoint,
        **_as_client(saved, {**form, "resource": saved.resource}),
    )
    host = urlsplit(saved.token_endpoint).netloc
    if status != 200 or reply is None:
        code = _error_code((reply or {}).get("error"))
        raise TokenRefused(code or f"HTTP {status} from {host}", final=status in (400, 401, 403))
    access, refresh = reply.get("access_token"), reply.get("refresh_token")
    lasts = reply.get("expires_in")
    if not isinstance(access, str) or not SECRET.fullmatch(access):
        raise LoginError(f"{host} didn't send a token Zwans can use.")
    if str(reply.get("token_type", "")).lower() != "bearer":
        raise LoginError(f"{host} sent a kind of token Zwans can't use.")
    if isinstance(lasts, str) and lasts.isdecimal():
        lasts = int(lasts)  # not what the spec says, but some do
    timed = isinstance(lasts, int | float) and not isinstance(lasts, bool)
    return saved.model_copy(
        update={
            "access_token": access,
            # One that isn't replaced goes on working.
            "refresh_token": refresh if isinstance(refresh, str) else saved.refresh_token,
            "expires_at": time.time() + lasts if timed and lasts is not None else None,
        }
    )


def _as_client(saved: Saved, form: dict[str, str]) -> dict[str, Any]:
    """The form and headers of a request that says which client it's from."""
    if saved.auth_method == "client_secret_basic":
        pair = f"{quote_plus(saved.client_id)}:{quote_plus(saved.client_secret)}"
        encoded = base64.b64encode(pair.encode()).decode()
        return {"form": form, "headers": {"Authorization": f"Basic {encoded}"}}
    form = {**form, "client_id": saved.client_id}
    if saved.auth_method == "client_secret_post":
        form["client_secret"] = saved.client_secret
    return {"form": form}


def _error_code(value: object) -> str:
    return value if isinstance(value, str) and ERROR_CODE.fullmatch(value) else ""


# -- a connection's token


class Authorizer:
    """What a connection to one server uses: its token while there is one, a refresh when it
    has run out, and SignInNeeded when neither will do."""

    def __init__(
        self,
        name: str,
        url: str,
        store: TokenStore,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = name
        self.url = url
        self.store = store
        self.transport = transport
        self.needed = False  # the last request was refused for want of a sign-in
        self._refreshing: set[asyncio.Task[str]] = set()

    def current(self) -> str | None:
        saved = self.store.load(self.url)
        return saved.access_token or None if saved is not None else None

    async def token(self) -> str | None:
        """The token to send, or None to ask without one, as the first time."""
        saved = self.store.load(self.url)
        if saved is None or not saved.usable:
            return None
        if saved.access_token and not saved.expired:
            return saved.access_token
        return await self.renew(saved.access_token)

    async def renew(self, refused: str) -> str:
        """A token in place of one that has run out or was refused. Raises SignInNeeded."""
        # Kept going when the call it's for is stopped: the refresh token in use may already
        # be spent, and the one that replaces it has to be saved.
        task = asyncio.create_task(self._refresh(refused))
        self._refreshing.add(task)
        task.add_done_callback(self._refreshed)
        return await asyncio.shield(task)

    def _refreshed(self, task: asyncio.Task[str]) -> None:
        self._refreshing.discard(task)
        if not task.cancelled():
            task.exception()  # looked at, so one nobody waited for isn't logged

    async def _refresh(self, refused: str) -> str:
        try:
            async with self.store.locked(self.url):
                # Read again now that nobody else is changing it: another call may have
                # refreshed it, or the person signed out.
                saved = self.store.load(self.url)
                if saved is None or not saved.usable:
                    raise self.sign_in()
                if saved.access_token not in ("", refused) and not saved.expired:
                    return saved.access_token
                if not saved.refresh_token:
                    raise self.sign_in()
                form = {"grant_type": "refresh_token", "refresh_token": saved.refresh_token}
                try:
                    async with _http(self.transport) as client:
                        saved = await _ask_for_tokens(client, saved, form)
                except TokenRefused as exc:
                    if not exc.final:
                        why = f"{self.name}: couldn't refresh the sign-in ({exc.code})"
                        raise McpError(why) from None
                    # Spent or withdrawn. What it could do is kept for the next sign-in.
                    spent = {"access_token": "", "refresh_token": ""}
                    self.store.save(saved.model_copy(update=spent))
                    raise self.sign_in() from None
                except LoginError as exc:
                    raise McpError(f"{self.name}: couldn't refresh the sign-in. {exc}") from exc
                self.store.save(saved)
                return saved.access_token
        except LockTimeout:
            raise McpError(f"{self.name}: another Zwans is still refreshing the sign-in") from None

    async def refusal(self, response: httpx.Response, token: str | None) -> McpError | None:
        """What to say of an answer that a sign-in would change, or None for any other."""
        if response.status_code == 401:
            return self.sign_in()
        if response.status_code == 403 and token is not None:
            said = challenge(response)
            if said.get("error") == "insufficient_scope":
                return await self.more_access(said.get("scope", ""))
        return None

    def state(self) -> str | None:
        """Whether the person is signed in ("signed_in") or has to be ("needed"), or None for
        a server that hasn't asked."""
        saved = self.store.load(self.url)
        if saved is not None and saved.usable and not saved.wanted:
            return "signed_in"
        return "needed" if self.needed or (saved is not None and saved.wanted) else None

    def sign_in(self, scope: str = "") -> SignInNeeded:
        self.needed = True
        return SignInNeeded(self.name, scope)

    async def more_access(self, scope: str) -> SignInNeeded:
        """A call was refused because the sign-in doesn't cover it. What it needs is kept, so
        that the next one asks for it."""
        scope = scopes(scope)
        with contextlib.suppress(LockTimeout):
            async with self.store.locked(self.url):
                saved = self.store.load(self.url)
                if saved is not None and scope:
                    wanted = scopes(saved.wanted, scope)
                    self.store.save(saved.model_copy(update={"wanted": wanted}))
        return self.sign_in(scope)

    async def close(self) -> None:
        await asyncio.gather(*self._refreshing, return_exceptions=True)


# -- signing in and out


@dataclass(frozen=True)
class _Service:
    """An authorization server, from metadata that has been checked."""

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str | None
    revocation_endpoint: str | None
    auth_methods: tuple[str, ...]
    scopes: tuple[str, ...]
    names_itself: bool  # it promises `iss` with every answer (RFC 9207)
    takes_documents: bool  # it accepts client ID metadata documents


class Login:
    """One sign-in: `begin()` gives the address to open in the person's browser, and `finish()`
    waits for them. `close()` when done, either way."""

    def __init__(
        self,
        name: str,
        url: str,
        store: TokenStore,
        *,
        headers: Mapping[str, str] | None = None,
        client: McpOAuthConfig | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = name
        self.url = url
        self.store = store
        self.headers = dict(headers or {})
        self.client = client
        self.scope = ""
        self._http = _http(transport)
        self._redirect = _Redirect()
        self._verifier = secrets.token_urlsafe(48)
        self._state = secrets.token_urlsafe(32)
        self._unsaved: Saved | None = None

    async def begin(self) -> str:
        """Everything up to the browser. Raises LoginError."""
        if not may_hold_token(self.url):
            raise LoginError(f"{self.name}'s address isn't HTTPS, so Zwans won't sign in to it.")
        resource, issuer, asked_for = await self._discover()
        service = await self._service(issuer)
        redirect_uri = await self._redirect.start(self.client.callback_port if self.client else 0)
        client_id, client_secret, method = await self._register(service, redirect_uri)
        before = self.store.load(self.url)
        if before is not None and before.issuer == service.issuer:
            # So a sign-in for more access doesn't lose what the last one had.
            asked_for = scopes(before.scope, before.wanted, asked_for)
        if asked_for and "offline_access" in service.scopes:
            asked_for = scopes(asked_for, "offline_access")  # a refresh token, that is
        self.scope = asked_for
        self._unsaved = Saved(
            name=self.name,
            url=self.url,
            resource=resource,
            issuer=service.issuer,
            token_endpoint=service.token_endpoint,
            revocation_endpoint=service.revocation_endpoint,
            client_id=client_id,
            client_secret=client_secret,
            auth_method=method,
            scope=asked_for,
        )
        digest = hashlib.sha256(self._verifier.encode()).digest()
        query = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": self._state,
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
            "resource": resource,
        }
        if asked_for:
            query["scope"] = asked_for
        self._redirect.expect(self._state, service.issuer, service.names_itself)
        at = service.authorization_endpoint
        return f"{at}{'&' if '?' in at else '?'}{urlencode(query, quote_via=quote)}"

    async def finish(self, timeout: float = LOGIN_TIMEOUT) -> None:
        """Wait for the browser to come back, and keep the tokens. Raises LoginError."""
        assert self._unsaved is not None, "begin() first"
        try:
            code = await asyncio.wait_for(self._redirect.answer, timeout)
        except TimeoutError:
            raise LoginError("Nobody signed in, so Zwans stopped waiting.") from None
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self._redirect.uri,
            "code_verifier": self._verifier,
        }
        try:
            signed_in = await _ask_for_tokens(self._http, self._unsaved, form)
            async with self.store.locked(self.url):
                self.store.save(signed_in)
        except TokenRefused as exc:
            raise LoginError(f"The sign-in was refused at the last step ({exc.code}).") from None
        except LockTimeout:
            raise LoginError("Another Zwans is busy with this sign-in. Try again.") from None

    async def close(self) -> None:
        self._redirect.close()
        await self._http.aclose()

    async def _discover(self) -> tuple[str, str, str]:
        """What to ask for a token to, who gives them, and the scopes to ask for."""
        refused, said = await self._ask_without_a_token()
        if where := said.get("resource_metadata"):
            places = [checked_url(where, "The address of its sign-in metadata", self.url)]
        else:
            parts = urlsplit(self.url)
            root = f"{parts.scheme}://{parts.netloc}/.well-known/oauth-protected-resource"
            path = parts.path.rstrip("/")
            places = [root + path, root] if path else [root]
        about = None
        for place in places:
            about = await _fetch(self._http, place)
            if about is not None:
                break
        ours = self.client.issuer if self.client is not None else None
        if about is None:
            if ours is not None:
                return canonical(self.url), ours, scopes(said.get("scope", ""))
            if not refused:
                raise LoginError(f"{self.name} doesn't ask for a sign-in.")
            raise LoginError(
                f"{self.name} wants a sign-in but doesn't say where, so Zwans can't do it. If it "
                "takes a token you can make yourself, put it in the server's `headers`."
            )
        resource = checked_url(about.get("resource"), "The resource in its metadata", self.url)
        if not covers(resource, self.url):
            raise LoginError(
                f"{self.name}'s sign-in metadata is about another server ({resource}), so Zwans "
                "won't use it."
            )
        listed = about.get("authorization_servers")
        servers = [s for s in listed if isinstance(s, str)] if isinstance(listed, list) else []
        if not servers:
            raise LoginError(f"{self.name}'s metadata doesn't say who signs people in.")
        if ours is not None and ours not in servers:
            raise LoginError(
                f"{self.name} now signs people in through {servers[0][:200]}, but the client in "
                f"the config is registered with {ours}."
            )
        supported = about.get("scopes_supported")
        usual = [s for s in supported if isinstance(s, str)] if isinstance(supported, list) else []
        return resource, ours or servers[0], scopes(said.get("scope") or " ".join(usual))

    async def _ask_without_a_token(self) -> tuple[bool, dict[str, str]]:
        """Whether the server refuses a caller it doesn't know, and what it says of signing
        in."""
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "zwans", "version": __version__},
            },
        }
        headers = {**self.headers, "Accept": "application/json, text/event-stream"}
        try:
            async with self._http.stream(
                "POST", self.url, json=message, headers=headers
            ) as response:
                return response.status_code == 401, challenge(response)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            why = str(exc) or type(exc).__name__
            raise LoginError(f"Couldn't reach {self.name}: {why}") from exc

    async def _service(self, issuer: str) -> _Service:
        """The authorization server `issuer` names, from its metadata."""
        checked_url(issuer, "The address of its sign-in service", self.url)
        parts = urlsplit(issuer)
        if parts.query:
            raise LoginError("The address of its sign-in service isn't one Zwans will use.")
        root, path = f"{parts.scheme}://{parts.netloc}/.well-known", parts.path.rstrip("/")
        places = [
            f"{root}/oauth-authorization-server{path}",
            f"{root}/openid-configuration{path}",
        ]
        if path:
            places.append(f"{parts.scheme}://{parts.netloc}{path}/.well-known/openid-configuration")
        about = None
        misnamed = False
        for place in places:
            found = await _fetch(self._http, place)
            if found is not None and found.get("issuer") == issuer:
                about = found
                break
            misnamed = misnamed or found is not None
        if about is None:
            why = "says it's another one" if misnamed else "has no metadata Zwans can read"
            raise LoginError(f"The sign-in service {issuer} {why}, so Zwans won't use it.")
        if "S256" not in _texts(about.get("code_challenge_methods_supported")):
            raise LoginError(f"{issuer} doesn't support PKCE (S256), which signing in needs.")

        def endpoint(key: str) -> str:
            return checked_url(about.get(key), f"The {key} of {parts.netloc}", self.url)

        return _Service(
            issuer=issuer,
            authorization_endpoint=endpoint("authorization_endpoint"),
            token_endpoint=endpoint("token_endpoint"),
            registration_endpoint=(
                endpoint("registration_endpoint") if about.get("registration_endpoint") else None
            ),
            revocation_endpoint=(
                endpoint("revocation_endpoint") if about.get("revocation_endpoint") else None
            ),
            auth_methods=_texts(about.get("token_endpoint_auth_methods_supported")),
            scopes=_texts(about.get("scopes_supported")),
            names_itself=about.get("authorization_response_iss_parameter_supported") is True,
            takes_documents=about.get("client_id_metadata_document_supported") is True,
        )

    async def _register(self, service: _Service, redirect_uri: str) -> tuple[str, str, str]:
        """The client's ID, its secret or "", and how it says who it is."""
        if self.client is not None:
            if self.client.issuer is None:
                # A client belongs to the service it was registered with. Without its name, a
                # server could send the ID, and the secret, to one of its own.
                raise LoginError(
                    f"{self.name} signs people in through {service.issuer}. If that's who your "
                    f'client_id is registered with, add issuer = "{service.issuer}" beside it.'
                )
            secret = self.client.client_secret
            return self.client.client_id, secret, _auth_method(secret, service.auth_methods)
        if service.registration_endpoint is None:
            documents = (
                " (it does take a client ID metadata document, but Zwans doesn't publish one)"
                if service.takes_documents
                else ""
            )
            raise LoginError(
                f"{service.issuer} doesn't let apps register themselves{documents}. Register one "
                "there yourself, then put its client_id and the issuer in the config, under "
                f"[mcp_servers.{self.name}.oauth]."
            )
        public = not service.auth_methods or "none" in service.auth_methods
        method = "none" if public else _auth_method("given", service.auth_methods)
        about = {
            "client_name": "Zwans",
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": method,
            "application_type": "native",
        }
        status, reply = await _send(self._http, "POST", service.registration_endpoint, body=about)
        given = (reply or {}).get("client_id")
        if status not in (200, 201) or not isinstance(given, str) or not given:
            code = _error_code((reply or {}).get("error")) or f"HTTP {status}"
            raise LoginError(
                f"{service.issuer} wouldn't register Zwans ({code}). Register a client there "
                "yourself, then put its client_id and the issuer in the config, under "
                f"[mcp_servers.{self.name}.oauth]."
            )
        assert reply is not None
        made = reply.get("client_secret")
        secret = made if isinstance(made, str) else ""
        settled = reply.get("token_endpoint_auth_method")
        if settled not in ("none", "client_secret_basic", "client_secret_post"):
            settled = _auth_method(secret, service.auth_methods)
        return given, secret, settled if secret else "none"


def _auth_method(secret: str, supported: Sequence[str]) -> str:
    if not secret:
        return "none"
    # Basic is what a service that doesn't say supports.
    if "client_secret_post" in supported and "client_secret_basic" not in supported:
        return "client_secret_post"
    return "client_secret_basic"


def _texts(value: object) -> tuple[str, ...]:
    return tuple(v for v in value if isinstance(v, str)) if isinstance(value, list) else ()


async def sign_out(
    saved: Saved, store: TokenStore, transport: httpx.AsyncBaseTransport | None = None
) -> None:
    """Forget a sign-in here, and ask the service to forget it too (RFC 7009), if it takes
    that. It's forgotten here either way."""
    with contextlib.suppress(LockTimeout):
        async with store.locked(saved.url):
            saved = store.load(saved.url) or saved  # a refresh may have just replaced it
            store.delete(saved.url)
    store.delete(saved.url)
    token = saved.refresh_token or saved.access_token
    if saved.revocation_endpoint is None or not token:
        return
    kind = "refresh_token" if saved.refresh_token else "access_token"
    with contextlib.suppress(LoginError):
        async with _http(transport) as client:
            form = {"token": token, "token_type_hint": kind}
            await _send(client, "POST", saved.revocation_endpoint, **_as_client(saved, form))


# -- the browser's way back

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Zwans</title>
<meta name="color-scheme" content="light dark">
<style>body{{font:16px system-ui;margin:20vh auto;max-width:28em;text-align:center}}</style>
<p>{text}</p></html>"""


class _Redirect:
    """A web server on 127.0.0.1 for the one request that ends a sign-in."""

    def __init__(self) -> None:
        self.uri = ""
        self.answer: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self._server: asyncio.Server | None = None
        self._state = ""
        self._issuer = ""
        self._names_itself = False

    async def start(self, port: int) -> str:
        try:
            self._server = await asyncio.start_server(self._serve, "127.0.0.1", port)
        except OSError as exc:
            raise LoginError(f"Couldn't open port {port} for the browser's way back.") from exc
        port = self._server.sockets[0].getsockname()[1]
        self.uri = f"http://127.0.0.1:{port}/callback"
        return self.uri

    def expect(self, state: str, issuer: str, names_itself: bool) -> None:
        self._state, self._issuer, self._names_itself = state, issuer, names_itself

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
        if not self.answer.done():
            self.answer.cancel()
        elif not self.answer.cancelled():
            self.answer.exception()  # looked at, so one nobody waited for isn't logged

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
            method, target, _ = request.split(b"\r\n", 1)[0].decode("latin-1").split(" ", 2)
            path, _, query = target.partition("?")
            if method != "GET" or path != "/callback":
                status, text = "404 Not Found", "There's nothing here."
            else:
                status, text = self._take(query)
            page = PAGE.format(text=html.escape(text)).encode()
            writer.write(
                f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\n"
                f"Content-Length: {len(page)}\r\nCache-Control: no-store\r\n"
                "Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'\r\n"
                "Referrer-Policy: no-referrer\r\nConnection: close\r\n\r\n".encode()
                + page
            )
            await writer.drain()
        except (ValueError, OSError, TimeoutError, EOFError, asyncio.LimitOverrunError):
            pass  # not a request, or a browser that went away
        finally:
            writer.close()

    def _take(self, query: str) -> tuple[str, str]:
        """Settle the sign-in with what came back. An answer to some other question, which any
        page the browser has open could send, changes nothing."""
        pairs = parse_qsl(query, keep_blank_values=True, max_num_fields=50)
        found = dict(pairs)
        state = found.get("state", "")
        if (
            len(found) != len(pairs)
            or not self._state
            or not secrets.compare_digest(state.encode(), self._state.encode())
            or self.answer.done()
        ):
            return "400 Bad Request", "This isn't the sign-in Zwans is waiting for."
        issuer = found.get("iss")
        # Before anything else it says is used, an error included.
        if issuer != self._issuer and (issuer is not None or self._names_itself):
            self._fail("The answer came from another sign-in service, so Zwans didn't use it.")
        elif "error" in found:
            code = _error_code(found["error"]) or "no reason given"
            self._fail(f"You weren't signed in ({code}).")
        elif not found.get("code"):
            self._fail("The sign-in service sent no code back.")
        else:
            self.answer.set_result(found["code"])
            return "200 OK", "Done. You can close this tab and go back to Zwans."
        return "200 OK", "You weren't signed in. Zwans says why."

    def _fail(self, why: str) -> None:
        self.answer.set_exception(LoginError(why))
