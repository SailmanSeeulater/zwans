"""Statuses, the moves allowed between them, types and priorities.

    todo -> in_progress -> review -> done
    todo -> closed (won't do); done -> closed; done/closed -> todo (reopen)
    in_progress -> todo; review -> in_progress
"""

from taskforge.errors import BadTransition, InvalidValue

STATUSES = ("todo", "in_progress", "review", "done", "closed")
RESOLVED = frozenset({"done", "closed"})
OPEN = tuple(status for status in STATUSES if status not in RESOLVED)

TRANSITIONS: dict[str, tuple[str, ...]] = {
    "todo": ("in_progress", "closed"),
    "in_progress": ("todo", "review", "done"),
    "review": ("in_progress", "done"),
    "done": ("todo", "closed"),
    "closed": ("todo",),
}

TYPES = ("bug", "task", "story")
PRIORITIES = ("low", "medium", "high", "urgent")


def check_status(status: str) -> str:
    status = status.strip().lower().replace(" ", "_").replace("-", "_")
    if status not in STATUSES:
        raise InvalidValue(f"Unknown status {status!r}; statuses are {', '.join(STATUSES)}.")
    return status


def check_type(kind: str) -> str:
    kind = kind.strip().lower()
    if kind not in TYPES:
        raise InvalidValue(f"Unknown type {kind!r}; types are {', '.join(TYPES)}.")
    return kind


def check_priority(priority: str) -> str:
    priority = priority.strip().lower()
    if priority not in PRIORITIES:
        raise InvalidValue(
            f"Unknown priority {priority!r}; priorities are {', '.join(PRIORITIES)}."
        )
    return priority


def rank(priority: str) -> int:
    return PRIORITIES.index(priority)


def check_move(issue_id: str, current: str, target: str) -> None:
    allowed = TRANSITIONS[current]
    if target not in allowed:
        raise BadTransition(issue_id, current, target, list(allowed))


def is_resolved(status: str) -> bool:
    return status in RESOLVED
