"""Response dicts: {"status": 200, "headers": {...}, "body": {...}}."""


def ok(body: dict | list, status: int = 200, headers: dict | None = None) -> dict:
    return {"status": status, "headers": dict(headers or {}), "body": body}


def created(body: dict | list) -> dict:
    return ok(body, status=201)


def error(status: int, code: str, message: str, headers: dict | None = None, **extra) -> dict:
    return ok({"error": code, "message": message, **extra}, status=status, headers=headers)
