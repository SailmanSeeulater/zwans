"""The errors shelfwise raises on purpose.

Each one carries a message id from the catalogues and its parameters, so it can be shown
in any language: `exc.text("de")`. `str(exc)` is the English text. A parameter that is
itself an error is shown in the same language as the message around it.
"""


class LibraryError(Exception):
    """Base class: something the user asked for can't be done."""

    def __init__(self, key: str, /, **params) -> None:
        super().__init__(key)
        self.key = key
        self.params = params

    def text(self, language: str = "en") -> str:
        from shelfwise.i18n import message

        params = {
            name: value.text(language) if isinstance(value, LibraryError) else value
            for name, value in self.params.items()
        }
        return message(language, self.key, **params)

    def __str__(self) -> str:
        return self.text("en")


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
        super().__init__("error.nothing_to_undo")
