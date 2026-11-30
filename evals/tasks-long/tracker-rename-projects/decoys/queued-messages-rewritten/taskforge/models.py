"""The records. Each is a dataclass that turns into a plain dict (a row) for the store and
back; `from_row` ignores keys it doesn't know and fills missing ones with their defaults,
so rows written by older releases (fewer keys) load too.

`to_dict` is the JSON shape the CLI's --json output, the exports and the webhook payloads
use.
"""

import copy
from dataclasses import MISSING, asdict, dataclass, field, fields
from typing import Self

from taskforge.compat import renamed_attribute
from taskforge.workflow import RESOLVED


class Record:
    def to_row(self) -> dict:
        return asdict(self)  # type: ignore[call-overload]

    @classmethod
    def from_row(cls, row: dict) -> Self:
        values = {}
        for spec in fields(cls):  # type: ignore[arg-type]
            if spec.name in row:
                values[spec.name] = copy.deepcopy(row[spec.name])
            elif spec.default is MISSING and spec.default_factory is MISSING:
                raise KeyError(f"{cls.__name__} row without {spec.name!r}")
        return cls(**values)

    def to_dict(self) -> dict:
        return self.to_row()

    def copy(self) -> Self:
        return copy.deepcopy(self)


@dataclass
class Workspace(Record):
    """A workspace: a key ("WEB"), a name and the issues filed under it."""

    key: str
    name: str
    description: str = ""
    lead: str = ""
    archived: bool = False
    next_number: int = 1
    created_at: str = ""
    updated_at: str = ""

    def to_row(self) -> dict:
        row = asdict(self)
        row["id"] = row.pop("key")
        return row

    @classmethod
    def from_row(cls, row: dict) -> Self:
        row = dict(row)
        row["key"] = row.pop("id")
        return super().from_row(row)

    def to_dict(self) -> dict:
        data = asdict(self)
        del data["next_number"]
        return data


Project = Workspace  # the 2.x name of the same class


@dataclass
class Issue(Record):
    id: str
    workspace: str
    title: str
    type: str = "task"
    status: str = "todo"
    priority: str = "medium"
    description: str = ""
    assignee: str = ""
    reporter: str = ""
    labels: list[str] = field(default_factory=list)  # sorted, no repeats
    estimate: int | None = None  # story points
    milestone_id: str | None = None
    watchers: list[str] = field(default_factory=list)  # sorted, no repeats
    created_at: str = ""
    updated_at: str = ""
    resolved_at: str | None = None

    project = renamed_attribute("workspace")

    @property
    def number(self) -> int:
        return int(self.id.rsplit("-", 1)[1])

    @property
    def open(self) -> bool:
        return self.status not in RESOLVED


@dataclass
class Comment(Record):
    id: str
    issue_id: str
    body: str
    author: str = ""
    created_at: str = ""


@dataclass
class Milestone(Record):
    id: str
    workspace: str
    name: str
    due: str | None = None  # YYYY-MM-DD
    closed: bool = False
    created_at: str = ""
    closed_at: str | None = None

    project = renamed_attribute("workspace")


@dataclass
class SavedFilter(Record):
    id: str
    name: str
    query: str
    owner: str = ""
    created_at: str = ""


@dataclass
class Subscription(Record):
    id: str
    url: str
    events: list[str] = field(default_factory=lambda: ["*"])
    workspace: str | None = None
    secret: str = ""
    active: bool = True
    created_at: str = ""

    project = renamed_attribute("workspace")

    def wants(self, event: str) -> bool:
        return self.active and ("*" in self.events or event in self.events)

    def to_dict(self) -> dict:
        data = asdict(self)
        del data["secret"]
        return data


@dataclass
class OutboxMessage(Record):
    id: str
    subscription_id: str
    event: str
    payload: dict
    created_at: str = ""
    attempts: int = 0
    next_attempt_at: str = ""
    delivered_at: str | None = None
    failed: bool = False
    last_error: str = ""

    @property
    def pending(self) -> bool:
        return self.delivered_at is None and not self.failed


@dataclass
class Mail(Record):
    id: str
    to: str
    subject: str
    body: str
    created_at: str = ""
    sent_at: str | None = None
