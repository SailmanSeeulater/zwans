"""Every error fixit raises on purpose is a FixitError, so callers can catch just that."""


class FixitError(Exception):
    pass


class NotFound(FixitError):
    def __init__(self, kind: str, key: str) -> None:
        super().__init__(f"No {kind} {key!r}.")
        self.kind = kind
        self.key = key


class ValidationError(FixitError):
    pass


class Conflict(FixitError):
    """A visit can't be booked: a technician is already busy then.

    `technician_ids` lists the technicians who are busy.
    """

    def __init__(self, message: str, technician_ids=()) -> None:
        super().__init__(message)
        self.technician_ids = list(technician_ids)


class OutsideHours(Conflict):
    """A visit falls outside a technician's working hours."""


class NothingToUndo(FixitError):
    def __init__(self) -> None:
        super().__init__("Nothing to undo.")


class StoreError(FixitError):
    pass


class ImportProblem(FixitError):
    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line
