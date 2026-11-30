"""The JSON API, as a plain object: requests and responses are dicts, nothing listens on a port.

    api = Api(room)
    api.handle({"method": "POST", "path": "/lists/l1/subscribers",
                "headers": {"Authorization": "Bearer mr_..."},
                "body": {"email": "ada@example.com"}})
    -> {"status": 201, "headers": {}, "body": {...the subscriber...}}

Every route but the signup form needs an API key in the Authorization header. Errors
come back as {"error": code, "message": text} with status 400 (invalid), 401 (no or bad
key), 404 (not found or another account's), 405 (wrong method) or 409 (already on the
list). After a successful request that changed something, the data file is saved.

Plan limits: an operation that doesn't fit is answered 403 ("quota_exceeded"), and each
key may make `api_per_minute` requests per calendar minute; more are answered 429 with
Retry-After. The minute counts live in this object only.
"""

from mailroom.api import routes
from mailroom.api.responses import error
from mailroom.errors import (
    Duplicate,
    Invalid,
    MailroomError,
    NotFound,
    QuotaExceeded,
    Unauthorized,
)
from mailroom.models import ApiKey


class Api:
    def __init__(self, room, autosave: bool = True) -> None:
        self.room = room
        self.autosave = autosave
        self._minutes: dict[str, tuple[str, int]] = {}

    def rate_limited(self, key: ApiKey, now: str) -> dict | None:
        """Count the request against its key's minute; a 429 response if there's no room."""
        allowed = self.room.limits(key.account_id)["api_per_minute"]
        if allowed is None:
            return None
        minute = now[:16]
        window, count = self._minutes.get(key.account_id, (minute, 0))
        if window != minute:
            count = 0
        if count >= allowed:
            wait = 60 - int(now[17:19])
            return error(
                429,
                "rate_limited",
                f"This key may make {allowed} requests a minute; try again in {wait}s.",
                headers={"Retry-After": str(wait)},
                retry_after=wait,
            )
        self._minutes[key.account_id] = (minute, count + 1)
        return None

    def authenticate(self, headers: dict) -> ApiKey:
        header = headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise Unauthorized("Send an API key as 'Authorization: Bearer <key>'.")
        key = self.room.accounts.key_for_token(token.strip())
        if key is None:
            raise Unauthorized("That API key is not valid.")
        return key

    def handle(self, request: dict) -> dict:
        method = str(request.get("method", "GET")).upper()
        path = str(request.get("path", "/")).rstrip("/") or "/"
        headers = {str(k).lower(): v for k, v in (request.get("headers") or {}).items()}
        body = request.get("body") or {}
        if not isinstance(body, dict):
            return error(400, "invalid", "The body must be a JSON object.")
        route, params, path_known = routes.match(method, path)
        if route is None:
            if path_known:
                return error(405, "method_not_allowed", f"{method} is not allowed here.")
            return error(404, "not_found", f"No endpoint {path}.")
        now = self.room.clock()
        try:
            key = None if route.public else self.authenticate(headers)
            if key is not None:
                refused = self.rate_limited(key, now)
                if refused is not None:
                    return refused
            response = route.handler(self.room, key, params, body)
        except Unauthorized as exc:
            return error(401, "unauthorized", str(exc))
        except QuotaExceeded as exc:
            return error(
                403,
                "quota_exceeded",
                str(exc),
                limit=exc.limit,
                used=exc.used,
                allowed=exc.allowed,
                requested=exc.requested,
            )
        except NotFound as exc:
            return error(404, "not_found", str(exc))
        except Duplicate as exc:
            return error(409, "duplicate", str(exc))
        except Invalid as exc:
            return error(400, "invalid", str(exc))
        except MailroomError as exc:
            return error(400, "error", str(exc))
        if method != "GET" and response["status"] < 400:
            self._save()
        return response

    def _save(self) -> None:
        if self.autosave and self.room.store.path is not None:
            self.room.save()
