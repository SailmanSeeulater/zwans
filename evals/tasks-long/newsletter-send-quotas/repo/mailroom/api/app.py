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
"""

from mailroom.api import routes
from mailroom.api.responses import error
from mailroom.errors import Duplicate, Invalid, MailroomError, NotFound, Unauthorized
from mailroom.models import ApiKey


class Api:
    def __init__(self, room, autosave: bool = True) -> None:
        self.room = room
        self.autosave = autosave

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
        try:
            key = None if route.public else self.authenticate(headers)
            response = route.handler(self.room, key, params, body)
        except Unauthorized as exc:
            return error(401, "unauthorized", str(exc))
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
