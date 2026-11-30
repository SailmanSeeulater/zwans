"""Errors. Everything fieldbook raises on purpose is a FieldbookError."""


class FieldbookError(Exception):
    """Something the user asked for can't be done."""


class NotFound(FieldbookError):
    def __init__(self, kind: str, record_id: str) -> None:
        super().__init__(f"No {kind} {record_id}.")
        self.kind = kind
        self.record_id = record_id


class ValidationError(FieldbookError):
    """A value is missing, malformed or not allowed."""


class InUse(FieldbookError):
    """A record can't be removed because others still point at it."""


class StoreError(FieldbookError):
    """The data file can't be read or written."""


class NothingToUndo(FieldbookError):
    def __init__(self) -> None:
        super().__init__("Nothing to undo.")


class ImportProblem(FieldbookError):
    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"Line {line}: {message}")
        self.line = line
        self.message = message


class SyncError(FieldbookError):
    """Two replicas can't be synced, or a replica id isn't right."""
