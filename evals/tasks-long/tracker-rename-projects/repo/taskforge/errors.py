"""Every error taskforge raises on purpose is a TrackerError, so callers can catch just that."""


class TrackerError(Exception):
    pass


class NotFound(TrackerError):
    def __init__(self, kind: str, key: str) -> None:
        super().__init__(f"No {kind} {key!r}.")
        self.kind = kind
        self.key = key


class InvalidValue(TrackerError):
    pass


class Conflict(TrackerError):
    pass


class BadTransition(TrackerError):
    def __init__(self, issue_id: str, current: str, target: str, allowed: list[str]) -> None:
        options = ", ".join(allowed) or "nothing"
        super().__init__(f"{issue_id} can't go from {current} to {target} (allowed: {options}).")
        self.issue_id = issue_id
        self.current = current
        self.target = target


class QueryError(TrackerError):
    pass


class NothingToUndo(TrackerError):
    def __init__(self) -> None:
        super().__init__("Nothing to undo.")


class StoreError(TrackerError):
    pass


class ImportProblem(TrackerError):
    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line
        self.message = message
