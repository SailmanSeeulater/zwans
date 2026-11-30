"""The 2.x names that still work now that projects are called workspaces.

Every use of an old name warns with DeprecationWarning (naming the new one); the new names
never warn. The helpers here also do the rewording old data needs: query text, event
names and undo labels.
"""

import functools
import re
import warnings

OLD_EVENTS = {
    "project.created": "workspace.created",
    "project.updated": "workspace.updated",
    "project.archived": "workspace.archived",
}

# A condition on the field "project": a word starting with "project:" or "-project:".
_PROJECT_TERM = re.compile(r"(?<!\S)(-?)project:", re.IGNORECASE)


def warn_renamed(old: str, new: str, stacklevel: int = 3) -> None:
    warnings.warn(
        f"{old} is deprecated since taskforge 3.0; use {new}",
        DeprecationWarning,
        stacklevel=stacklevel,
    )


def renamed_keyword(old: str = "project", new: str = "workspace"):
    """Let a function that now takes `new=` still take `old=`, with a warning."""

    def decorate(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            if old in kwargs:
                if new in kwargs:
                    raise TypeError(f"{func.__name__}() got both {old}= and {new}=")
                warn_renamed(f"{old}=", f"{new}=")
                kwargs[new] = kwargs.pop(old)
            return func(*args, **kwargs)

        return wrapper

    return decorate


def renamed_function(func, old: str):
    """`func` under its 2.x name: same arguments and result, plus a warning."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        warn_renamed(old, func.__qualname__)
        return func(*args, **kwargs)

    wrapper.__name__ = old.rsplit(".", 1)[-1]
    return wrapper


def renamed_attribute(new: str) -> property:
    """A read-only property under the 2.x name that reads the 3.0 attribute."""

    def read(self):
        warn_renamed(f"{type(self).__name__}.project", f"{type(self).__name__}.{new}")
        return getattr(self, new)

    return property(read)


def new_event(name: str) -> str:
    return OLD_EVENTS.get(name, name)


def new_events(names) -> list[str]:
    """Event names in 3.0 spelling, each once, in the order given."""
    wanted: list[str] = []
    for name in names:
        name = new_event(name)
        if name not in wanted:
            wanted.append(name)
    return wanted


def reword_query(text: str) -> str:
    """`-Project:web is:open` -> `-workspace:web is:open`; nothing else changes."""
    return _PROJECT_TERM.sub(r"\1workspace:", text)


def reword(text: str) -> str:
    """Text for people: project -> workspace, keeping the case of the first letter."""
    return text.replace("project", "workspace").replace("Project", "Workspace")
