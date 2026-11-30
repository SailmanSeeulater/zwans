"""Errors. Everything mailroom raises on purpose is a MailroomError."""


class MailroomError(Exception):
    """Something the user asked for can't be done; the message says why."""


class NotFound(MailroomError):
    def __init__(self, kind: str, key: str) -> None:
        super().__init__(f"No {kind} {key!r}.")
        self.kind = kind
        self.key = key


class Invalid(MailroomError):
    """A value that doesn't fit: a bad address, an unknown field, a wrong state."""


class Duplicate(Invalid):
    """The address is already on the list."""


class Unauthorized(MailroomError):
    """An API request without a valid key."""


class NothingToUndo(MailroomError):
    def __init__(self) -> None:
        super().__init__("Nothing to undo.")


class StoreError(MailroomError):
    """The data file can't be read or written."""


class QuotaExceeded(MailroomError):
    """An operation would take the account past one of its plan's limits."""

    def __init__(self, limit: str, used: int, allowed: int, requested: int) -> None:
        super().__init__(
            f"{limit} quota exceeded: {used} of {allowed} used, {requested} more requested"
        )
        self.limit = limit
        self.used = used
        self.allowed = allowed
        self.requested = requested


class ImportProblem(MailroomError):
    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line
