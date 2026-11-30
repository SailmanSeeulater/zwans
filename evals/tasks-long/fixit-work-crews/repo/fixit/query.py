"""The order query language of `fixit order find` and `Fixit.find_orders`.

    status:open priority:high assignee:t2 leak kitchen

Terms with a colon are filters, the rest is searched as text (see index/search.py).
Filters: `status:` (a status, `open` or `closed`), `priority:`, `category:`,
`building:` (an id), `unit:` (an id), `assignee:` (a technician id, or `none`) and
`overdue:yes`. Several filters all have to match; a filter given twice matches either
value (`priority:high priority:emergency`).
"""

from dataclasses import dataclass, field

from fixit.errors import ValidationError
from fixit.models import CATEGORIES, PRIORITIES, STATUSES

FILTERS = ("status", "priority", "category", "building", "unit", "assignee", "overdue")


@dataclass
class Query:
    filters: dict[str, list[str]] = field(default_factory=dict)
    text: str = ""

    def values(self, name: str) -> list[str]:
        return self.filters.get(name, [])


def parse(text: str) -> Query:
    query = Query()
    words = []
    for token in (text or "").split():
        name, colon, value = token.partition(":")
        if not colon or not value:
            words.append(token)
            continue
        name = name.lower()
        if name not in FILTERS:
            raise ValidationError(f"{name!r} is not a filter ({', '.join(FILTERS)}).")
        value = value.lower() if name != "assignee" or value.lower() == "none" else value
        _check(name, value)
        query.filters.setdefault(name, []).append(value)
    query.text = " ".join(words)
    return query


def _check(name: str, value: str) -> None:
    if name == "status" and value not in (*STATUSES, "open", "closed"):
        raise ValidationError(f"{value!r} is not a status.")
    if name == "priority" and value not in PRIORITIES:
        raise ValidationError(f"{value!r} is not a priority.")
    if name == "category" and value not in CATEGORIES:
        raise ValidationError(f"{value!r} is not a category.")
    if name == "overdue" and value not in ("yes", "no"):
        raise ValidationError("overdue: takes yes or no.")
