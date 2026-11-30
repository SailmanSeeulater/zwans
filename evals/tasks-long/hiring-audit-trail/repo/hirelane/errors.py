"""Errors. Everything hirelane refuses to do raises a HirelaneError (or a subclass), whose
message is written for the person at the keyboard."""


class HirelaneError(Exception):
    """Something the user asked for can't be done."""


class NotFound(HirelaneError):
    def __init__(self, kind: str, record_id: str) -> None:
        super().__init__(f"No {kind} {record_id!r}.")
        self.kind = kind
        self.record_id = record_id


class InvalidValue(HirelaneError):
    """A value given for a field doesn't fit it."""


class InvalidMove(HirelaneError):
    """An application can't go to the stage asked for."""


class Conflict(HirelaneError):
    """The change clashes with something already there (an interviewer's diary, a duplicate)."""


class StoreError(HirelaneError):
    """The data file can't be read or written."""


class NothingToUndo(HirelaneError):
    def __init__(self) -> None:
        super().__init__("Nothing to undo.")


class ImportProblem(HirelaneError):
    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line
