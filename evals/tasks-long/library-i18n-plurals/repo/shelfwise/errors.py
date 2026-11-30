"""The errors shelfwise raises on purpose.

Each one carries a message meant for the person at the desk; the CLI prints it after
"error: ".
"""


class LibraryError(Exception):
    """Base class: something the user asked for can't be done."""


class NotFound(LibraryError):
    pass


class InvalidValue(LibraryError):
    pass


class PolicyError(LibraryError):
    """The lending rules say no: a blocked card, too many loans, no renewals left."""


class StateError(LibraryError):
    """The record isn't in a state that allows this (a copy that isn't on loan...)."""


class StoreError(LibraryError):
    pass


class BackupError(LibraryError):
    pass


class NothingToUndo(LibraryError):
    def __init__(self) -> None:
        super().__init__("Nothing to undo.")
