"""The records, as the services hand them out.

Each model is built from a row of the store (`from_row`) and turned back into one
(`to_row`). Models are snapshots: changing one changes nothing until a service saves it.
"""

from dataclasses import asdict, dataclass, field

CATEGORIES = ("plumbing", "electrical", "hvac", "carpentry", "appliance", "general")
PRIORITIES = ("emergency", "high", "normal", "low")
STATUSES = ("new", "assigned", "scheduled", "in_progress", "on_hold", "done", "cancelled")
OPEN_STATUSES = ("new", "assigned", "scheduled", "in_progress", "on_hold")
CLOSED_STATUSES = ("done", "cancelled")
VISIT_STATUSES = ("booked", "done", "cancelled")


def _pick(cls, row: dict) -> dict:
    names = cls.__dataclass_fields__
    return {key: value for key, value in row.items() if key in names}


@dataclass
class Building:
    id: str
    name: str
    address: str = ""
    manager: str = ""
    created_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Building":
        return cls(**_pick(cls, row))

    def to_row(self) -> dict:
        return asdict(self)


@dataclass
class Unit:
    id: str
    building_id: str
    label: str
    floor: int | None = None

    @classmethod
    def from_row(cls, row: dict) -> "Unit":
        return cls(**_pick(cls, row))

    def to_row(self) -> dict:
        return asdict(self)


@dataclass
class Resident:
    id: str
    unit_id: str
    name: str
    email: str = ""
    phone: str = ""
    created_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Resident":
        return cls(**_pick(cls, row))

    def to_row(self) -> dict:
        return asdict(self)


@dataclass
class Technician:
    id: str
    name: str
    email: str = ""
    phone: str = ""
    skills: list[str] = field(default_factory=list)
    hours: dict[str, str] | None = None
    active: bool = True
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Technician":
        data = _pick(cls, row)
        data["skills"] = list(data.get("skills", []))
        hours = data.get("hours")
        data["hours"] = dict(hours) if hours is not None else None
        return cls(**data)

    def to_row(self) -> dict:
        return asdict(self)

    def can_do(self, category: str) -> bool:
        return category == "general" or category in self.skills


@dataclass
class Vendor:
    id: str
    name: str
    email: str = ""
    categories: list[str] = field(default_factory=list)

    @classmethod
    def from_row(cls, row: dict) -> "Vendor":
        data = _pick(cls, row)
        data["categories"] = list(data.get("categories", []))
        return cls(**data)

    def to_row(self) -> dict:
        return asdict(self)


@dataclass
class WorkOrder:
    id: str
    unit_id: str
    building_id: str
    title: str
    description: str = ""
    category: str = "general"
    priority: str = "normal"
    status: str = "new"
    resident_id: str | None = None
    assignees: list[str] = field(default_factory=list)
    vendor_id: str | None = None
    created_at: str = ""
    updated_at: str = ""
    due_at: str = ""
    closed_at: str | None = None
    escalation_level: int = 0
    warned: bool = False

    @classmethod
    def from_row(cls, row: dict) -> "WorkOrder":
        data = _pick(cls, row)
        data["assignees"] = list(data.get("assignees", []))
        return cls(**data)

    def to_row(self) -> dict:
        return asdict(self)

    @property
    def assignee(self) -> str | None:
        """The lead: the first member of the crew, or None for an empty crew."""
        return self.assignees[0] if self.assignees else None

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_STATUSES


@dataclass
class Visit:
    id: str
    order_id: str
    start: str
    minutes: int
    technician_ids: list[str] = field(default_factory=list)
    status: str = "booked"
    worked: int | None = None
    created_at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "Visit":
        data = _pick(cls, row)
        data["technician_ids"] = list(data.get("technician_ids", []))
        return cls(**data)

    def to_row(self) -> dict:
        return asdict(self)

    @property
    def technician_id(self) -> str | None:
        """The first technician the visit books, or None."""
        return self.technician_ids[0] if self.technician_ids else None


@dataclass
class PartUse:
    id: str
    order_id: str
    part: str
    quantity: int
    technician_id: str
    at: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "PartUse":
        return cls(**_pick(cls, row))

    def to_row(self) -> dict:
        return asdict(self)


@dataclass
class LogEntry:
    id: str
    order_id: str
    at: str
    kind: str
    text: str

    @classmethod
    def from_row(cls, row: dict) -> "LogEntry":
        return cls(**_pick(cls, row))


@dataclass
class Notice:
    id: str
    at: str
    to: str
    kind: str
    order_id: str
    text: str

    @classmethod
    def from_row(cls, row: dict) -> "Notice":
        return cls(**_pick(cls, row))


@dataclass
class Subscription:
    id: str
    url: str
    events: list[str]
    technician_id: str | None = None
    secret: str = ""
    active: bool = True

    @classmethod
    def from_row(cls, row: dict) -> "Subscription":
        data = _pick(cls, row)
        data["events"] = list(data.get("events", []))
        return cls(**data)

    def to_row(self) -> dict:
        return asdict(self)


@dataclass
class OutboxMessage:
    id: str
    subscription_id: str
    event: str
    payload: dict
    created_at: str
    status: str = "pending"
    attempts: int = 0
    next_attempt_at: str | None = None
    last_error: str = ""

    @classmethod
    def from_row(cls, row: dict) -> "OutboxMessage":
        return cls(**_pick(cls, row))

    def to_row(self) -> dict:
        return asdict(self)
