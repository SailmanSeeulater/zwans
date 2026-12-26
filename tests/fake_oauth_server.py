"""An MCP server that needs a sign-in, and the authorization server that gives one, for the
tests. Both are real HTTP servers on 127.0.0.1, each on a port of its own.

The authorization server is strict where a real one would be: it checks the redirect address,
PKCE, `resource` and the client, takes a code once, and gives a new refresh token with every
refresh. A refresh token used twice ends the whole sign-in. The attributes of FakeOAuth make
it, or the MCP server, misbehave.

Run it by itself to try Zwans against it: `python tests/fake_oauth_server.py`.
"""

import base64
import hashlib
import json
import secrets
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, parse_qsl, unquote_plus, urlencode, urlsplit

TOOLS = [
    {
        "name": "echo",
        "description": "Return the text.",
        "inputSchema": {"type": "object"},
        "annotations": {"readOnlyHint": True},
    },
    {"name": "publish", "description": "Needs files:write.", "inputSchema": {"type": "object"}},
    {"name": "headers", "description": "What it was sent.", "inputSchema": {"type": "object"}},
]


class FakeOAuth:
    def __init__(self) -> None:
        self.open = False  # the MCP server takes anyone
        self.scope = "files:read"  # what its 401 asks for; "" says nothing
        self.points_to_metadata = True  # whether its 401 says where its metadata is
        self.redirect_to = ""  # the MCP server answers everything with a redirect there
        self.about: dict[str, Any] = {}  # changes to the protected resource metadata
        self.service: dict[str, Any] = {}  # changes to the authorization server's metadata
        self.openid = False  # its metadata is only at the OpenID Connect address
        self.deny = False
        self.answer: dict[str, str | None] = {}  # changes to what comes back in the browser
        self.lasts: int | None = 3600  # seconds an access token does
        self.rotates = True
        self.token_status = 0  # the token endpoint fails with this

        self.requests: list[tuple[str, str, dict[str, str]]] = []  # method, path, headers
        self.asked: list[dict[str, str]] = []  # authorization requests
        self.traded: list[dict[str, str]] = []  # token requests
        self.revoked: list[str] = []
        self.registered: dict[str, dict[str, Any]] = {}
        self.secrets: dict[str, str] = {}  # clients that have one
        self.tokens: dict[str, str] = {}  # access tokens that work, and their scopes
        self.refreshes: dict[str, tuple[str, str]] = {}  # refresh token: client, scope
        self.spent: set[str] = set()
        self._codes: dict[str, dict[str, str]] = {}
        self._lock = threading.Lock()

        self._servers = [self._start(self._mcp), self._start(self._auth)]
        self.site, self.issuer = (f"http://127.0.0.1:{s.server_address[1]}" for s in self._servers)
        self.url = f"{self.site}/mcp"

    def close(self) -> None:
        for server in self._servers:
            server.shutdown()
            server.server_close()

    def expire(self) -> None:
        """Every access token stops working, as when their time is up."""
        self.tokens.clear()

    # -- the MCP server

    def _mcp(self, ask: "_Request") -> None:
        if ask.path.startswith("/.well-known/oauth-protected-resource"):
            if self.open or ask.path != "/.well-known/oauth-protected-resource/mcp":
                return ask.reply(404, {})
            about = {
                "resource": self.url,
                "authorization_servers": [self.issuer],
                "scopes_supported": ["files:read", "files:list"],
            }
            return ask.reply(200, {**about, **self.about})
        if self.redirect_to:
            return ask.reply(307, {}, {"Location": self.redirect_to})
        token = ask.headers.get("authorization", "").removeprefix("Bearer ")
        if not self.open and token not in self.tokens:
            says = ["Bearer"]
            if self.points_to_metadata:
                where = f"{self.site}/.well-known/oauth-protected-resource/mcp"
                says.append(f'resource_metadata="{where}"')
            if self.scope:
                says.append(f'scope="{self.scope}"')
            header = says[0] + " " + ", ".join(says[1:])
            return ask.reply(401, {}, {"WWW-Authenticate": header})
        if ask.method != "POST":
            return ask.reply(200, {})
        message = json.loads(ask.body)
        if "id" not in message:
            return ask.reply(202, {})
        method, params = message["method"], message.get("params", {})
        result: dict[str, Any] = {}
        if method == "initialize":
            result = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "fake"}}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            text = str(params["arguments"].get("text", ""))
            if params["name"] == "publish":
                if "files:write" not in self.tokens.get(token, "").split():
                    header = 'Bearer error="insufficient_scope", scope="files:write"'
                    return ask.reply(403, {}, {"WWW-Authenticate": header})
                text = "published"
            elif params["name"] == "headers":
                text = json.dumps(ask.headers)
            result = {"content": [{"type": "text", "text": text}]}
        ask.reply(200, {"jsonrpc": "2.0", "id": message["id"], "result": result})

    # -- the authorization server

    def _auth(self, ask: "_Request") -> None:
        place = "openid-configuration" if self.openid else "oauth-authorization-server"
        form = dict(parse_qsl(ask.body.decode()))
        if ask.path == f"/.well-known/{place}":
            about: dict[str, Any] = {
                "issuer": self.issuer,
                "authorization_endpoint": f"{self.issuer}/authorize",
                "token_endpoint": f"{self.issuer}/token",
                "registration_endpoint": f"{self.issuer}/register",
                "revocation_endpoint": f"{self.issuer}/revoke",
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none", "client_secret_basic"],
                "authorization_response_iss_parameter_supported": True,
            }
            about.update(self.service)
            return ask.reply(200, {k: v for k, v in about.items() if v is not None})
        if ask.path == "/register":
            client = f"client-{len(self.registered) + 1}"
            self.registered[client] = json.loads(ask.body)
            return ask.reply(201, {**self.registered[client], "client_id": client})
        if ask.path == "/authorize":
            return self._authorize(ask, dict(parse_qsl(ask.query)))
        if ask.path == "/token":
            self.traded.append(form)
            if self.token_status:
                return ask.reply(self.token_status, {"error": "server_error"})
            with self._lock:
                return self._token(ask, form)
        if ask.path == "/revoke":
            self.revoked.append(form["token"])
            return ask.reply(200, {})
        ask.reply(404, {})

    def _authorize(self, ask: "_Request", query: dict[str, str]) -> None:
        self.asked.append(query)
        known = self.registered.get(query["client_id"])
        if known is None and query["client_id"] not in self.secrets:
            return ask.reply(400, {"error": "unknown client"})
        if known is not None and query["redirect_uri"] not in known["redirect_uris"]:
            return ask.reply(400, {"error": "unknown redirect_uri"})
        code = secrets.token_urlsafe(8)
        self._codes[code] = query
        answer: dict[str, str | None] = {"state": query["state"], "iss": self.issuer}
        answer |= {"error": "access_denied"} if self.deny else {"code": code}
        answer |= self.answer
        back = urlencode({k: v for k, v in answer.items() if v is not None})
        ask.reply(302, {}, {"Location": f"{query['redirect_uri']}?{back}"})

    def _token(self, ask: "_Request", form: dict[str, str]) -> None:
        def refuse(code: str) -> None:
            ask.reply(400, {"error": code})

        client = form.get("client_id", "")
        basic = ask.headers.get("authorization", "")
        if basic.startswith("Basic "):
            client, _, secret = base64.b64decode(basic[6:]).decode().partition(":")
            client = unquote_plus(client)
            if self.secrets.get(client) != unquote_plus(secret):
                return refuse("invalid_client")
        elif client in self.secrets:
            return refuse("invalid_client")
        if form.get("resource") != self.about.get("resource", self.url):
            return refuse("invalid_target")
        if form["grant_type"] == "authorization_code":
            asked = self._codes.pop(form["code"], None)
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            proof = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if (
                asked is None
                or asked["code_challenge"] != proof
                or asked["redirect_uri"] != form["redirect_uri"]
                or asked["client_id"] != client
            ):
                return refuse("invalid_grant")
            scope = asked.get("scope", "")
        else:
            used = form["refresh_token"]
            if used in self.spent:  # stolen, for all it knows
                self.refreshes.clear()
                self.tokens.clear()
            if used not in self.refreshes or self.refreshes[used][0] != client:
                return refuse("invalid_grant")
            scope = self.refreshes[used][1]
            if self.rotates:
                del self.refreshes[used]
                self.spent.add(used)
        access = f"access-{secrets.token_urlsafe(16)}"
        self.tokens[access] = scope
        reply: dict[str, Any] = {"access_token": access, "token_type": "Bearer", "scope": scope}
        if self.lasts is not None:
            reply["expires_in"] = self.lasts
        if self.rotates or form["grant_type"] == "authorization_code":
            refresh = f"refresh-{secrets.token_urlsafe(16)}"
            self.refreshes[refresh] = (client, scope)
            reply["refresh_token"] = refresh
        ask.reply(200, reply)

    def _start(self, answer: Callable[["_Request"], None]) -> ThreadingHTTPServer:
        seen = self.requests

        class Handler(BaseHTTPRequestHandler):
            def _any(self) -> None:
                length = int(self.headers.get("content-length") or 0)
                request = _Request(self, self.rfile.read(length))
                seen.append((request.method, self.path, request.headers))
                answer(request)

            do_GET = do_POST = do_DELETE = _any

            def log_message(self, *args: object) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        return server


class _Request:
    def __init__(self, handler: BaseHTTPRequestHandler, body: bytes) -> None:
        self._handler = handler
        self.body = body
        self.method = handler.command
        parts = urlsplit(handler.path)
        self.path, self.query = parts.path, parts.query
        self.headers = {key.lower(): value for key, value in handler.headers.items()}

    def reply(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
        data = json.dumps(body).encode()
        self._handler.send_response(status)
        self._handler.send_header("Content-Type", "application/json")
        self._handler.send_header("Content-Length", str(len(data)))
        for key, value in (headers or {}).items():
            self._handler.send_header(key, value)
        self._handler.end_headers()
        self._handler.wfile.write(data)


def query_of(url: str) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}


if __name__ == "__main__":
    fake = FakeOAuth()
    print(f'[mcp_servers.fake]\nurl = "{fake.url}"', flush=True)
    threading.Event().wait()
