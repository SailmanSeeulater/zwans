"""The records, as the services hand them out.

Each model reads itself from a store row (`from_row`) and writes itself back (`to_row`).
Rows hold dates as ISO strings; models hold `datetime.date`.

`Policy` is the lending policy kept in the settings row; `shelfwise policy set NAME VALUE`
changes one value, and unknown names and values below the minimum are refused.
"""

from dataclasses import asdict, dataclass, field, fields, replace
from datetime import date

from shelfwise.dates import from_iso, iso
from shelfwise.errors import InvalidValue

COPY_STATUSES = ("available", "on_loan", "in_transit", "on_hold_shelf", "lost", "withdrawn")
HOLD_STATUSES = ("waiting", "in_transit", "ready", "collected", "cancelled", "expired")
NOTICE_KINDS = ("welcome", "due_soon", "overdue", "hold_ready", "hold_expired", "blocked")


@dataclass(frozen=True)
class Branch:
    id: str
    code: str
    name: str
    open: bool = True

    @classmethod
    def from_row(cls, row: dict) -> "Branch":
        return cls(row["id"], row["code"], row["name"], row.get("open", True))

    def to_row(self) -> dict:
        return {"id": self.id, "code": self.code, "name": self.name, "open": self.open}


@dataclass(frozen=True)
class Title:
    id: str
    title: str
    author: str = ""
    isbn: str = ""
    year: int | None = None
    subjects: list[str] = field(default_factory=list)
    added_on: date | None = None

    @classmethod
    def from_row(cls, row: dict) -> "Title":
        return cls(
            id=row["id"],
            title=row["title"],
            author=row.get("author", ""),
            isbn=row.get("isbn", ""),
            year=row.get("year"),
            subjects=list(row.get("subjects", [])),
            added_on=from_iso(row.get("added_on")),
        )

    def to_row(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "author": self.author,
            "isbn": self.isbn,
            "year": self.year,
            "subjects": list(self.subjects),
            "added_on": iso(self.added_on),
        }

    @property
    def label(self) -> str:
        return f"{self.title} ({self.author})" if self.author else self.title


@dataclass(frozen=True)
class Copy:
    id: str
    title_id: str
    barcode: str
    home_branch: str
    branch: str
    status: str = "available"
    added_on: date | None = None

    @classmethod
    def from_row(cls, row: dict) -> "Copy":
        return cls(
            id=row["id"],
            title_id=row["title_id"],
            barcode=row["barcode"],
            home_branch=row["home_branch"],
            branch=row["branch"],
            status=row.get("status", "available"),
            added_on=from_iso(row.get("added_on")),
        )

    def to_row(self) -> dict:
        return {
            "id": self.id,
            "title_id": self.title_id,
            "barcode": self.barcode,
            "home_branch": self.home_branch,
            "branch": self.branch,
            "status": self.status,
            "added_on": iso(self.added_on),
        }

    def moved(self, **changes) -> "Copy":
        return replace(self, **changes)


@dataclass(frozen=True)
class Member:
    id: str
    name: str
    card: str
    email: str = ""
    branch_id: str = ""
    status: str = "active"
    joined_on: date | None = None
    blocked_until: date | None = None
    language: str | None = None

    @classmethod
    def from_row(cls, row: dict) -> "Member":
        return cls(
            id=row["id"],
            name=row["name"],
            card=row["card"],
            email=row.get("email", ""),
            branch_id=row.get("branch_id", ""),
            status=row.get("status", "active"),
            joined_on=from_iso(row.get("joined_on")),
            blocked_until=from_iso(row.get("blocked_until")),
            language=row.get("language"),
        )

    def to_row(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "card": self.card,
            "email": self.email,
            "branch_id": self.branch_id,
            "status": self.status,
            "joined_on": iso(self.joined_on),
            "blocked_until": iso(self.blocked_until),
            "language": self.language,
        }

    @property
    def active(self) -> bool:
        return self.status == "active"

    def blocked_on(self, day: date) -> bool:
        return self.blocked_until is not None and self.blocked_until > day


@dataclass(frozen=True)
class Loan:
    id: str
    copy_id: str
    member_id: str
    branch_id: str
    out_on: date
    due_on: date
    renewals: int = 0
    returned_on: date | None = None
    returned_to: str | None = None
    due_soon_sent: bool = False
    overdue_sent: bool = False

    @classmethod
    def from_row(cls, row: dict) -> "Loan":
        return cls(
            id=row["id"],
            copy_id=row["copy_id"],
            member_id=row["member_id"],
            branch_id=row["branch_id"],
            out_on=date.fromisoformat(row["out_on"]),
            due_on=date.fromisoformat(row["due_on"]),
            renewals=row.get("renewals", 0),
            returned_on=from_iso(row.get("returned_on")),
            returned_to=row.get("returned_to"),
            due_soon_sent=row.get("due_soon_sent", False),
            overdue_sent=row.get("overdue_sent", False),
        )

    def to_row(self) -> dict:
        return {
            "id": self.id,
            "copy_id": self.copy_id,
            "member_id": self.member_id,
            "branch_id": self.branch_id,
            "out_on": iso(self.out_on),
            "due_on": iso(self.due_on),
            "renewals": self.renewals,
            "returned_on": iso(self.returned_on),
            "returned_to": self.returned_to,
            "due_soon_sent": self.due_soon_sent,
            "overdue_sent": self.overdue_sent,
        }

    @property
    def open(self) -> bool:
        return self.returned_on is None

    def days_overdue(self, day: date) -> int:
        return max(0, (day - self.due_on).days)


@dataclass(frozen=True)
class Hold:
    id: str
    title_id: str
    member_id: str
    pickup_branch: str
    placed_on: date
    status: str = "waiting"
    copy_id: str | None = None
    ready_until: date | None = None

    @classmethod
    def from_row(cls, row: dict) -> "Hold":
        return cls(
            id=row["id"],
            title_id=row["title_id"],
            member_id=row["member_id"],
            pickup_branch=row["pickup_branch"],
            placed_on=date.fromisoformat(row["placed_on"]),
            status=row.get("status", "waiting"),
            copy_id=row.get("copy_id"),
            ready_until=from_iso(row.get("ready_until")),
        )

    def to_row(self) -> dict:
        return {
            "id": self.id,
            "title_id": self.title_id,
            "member_id": self.member_id,
            "pickup_branch": self.pickup_branch,
            "placed_on": iso(self.placed_on),
            "status": self.status,
            "copy_id": self.copy_id,
            "ready_until": iso(self.ready_until),
        }

    @property
    def live(self) -> bool:
        return self.status in ("waiting", "in_transit", "ready")


@dataclass(frozen=True)
class Transfer:
    id: str
    copy_id: str
    from_branch: str
    to_branch: str
    sent_on: date
    reason: str = "home"
    hold_id: str | None = None
    received_on: date | None = None

    @classmethod
    def from_row(cls, row: dict) -> "Transfer":
        return cls(
            id=row["id"],
            copy_id=row["copy_id"],
            from_branch=row["from_branch"],
            to_branch=row["to_branch"],
            sent_on=date.fromisoformat(row["sent_on"]),
            reason=row.get("reason", "home"),
            hold_id=row.get("hold_id"),
            received_on=from_iso(row.get("received_on")),
        )

    def to_row(self) -> dict:
        return {
            "id": self.id,
            "copy_id": self.copy_id,
            "from_branch": self.from_branch,
            "to_branch": self.to_branch,
            "sent_on": iso(self.sent_on),
            "reason": self.reason,
            "hold_id": self.hold_id,
            "received_on": iso(self.received_on),
        }


@dataclass(frozen=True)
class Notice:
    id: str
    member_id: str
    kind: str
    subject: str
    body: str
    created_on: date
    sent_on: date | None = None
    language: str = "en"

    @classmethod
    def from_row(cls, row: dict) -> "Notice":
        return cls(
            id=row["id"],
            member_id=row["member_id"],
            kind=row["kind"],
            subject=row["subject"],
            body=row["body"],
            created_on=date.fromisoformat(row["created_on"]),
            sent_on=from_iso(row.get("sent_on")),
            language=row.get("language", "en"),
        )

    def to_row(self) -> dict:
        return {
            "id": self.id,
            "member_id": self.member_id,
            "kind": self.kind,
            "subject": self.subject,
            "body": self.body,
            "created_on": iso(self.created_on),
            "sent_on": iso(self.sent_on),
            "language": self.language,
        }


@dataclass(frozen=True)
class Policy:
    loan_days: int = 21
    max_renewals: int = 2
    max_loans: int = 8
    max_holds: int = 5
    hold_shelf_days: int = 7
    due_soon_days: int = 2
    block_days_per_day_late: int = 1
    max_block_days: int = 30

    @classmethod
    def from_dict(cls, data: dict | None) -> "Policy":
        data = data or {}
        known = {f.name for f in fields(cls)}
        return cls(**{key: int(value) for key, value in data.items() if key in known})

    def to_dict(self) -> dict:
        return asdict(self)

    def with_value(self, name: str, value: str | int) -> "Policy":
        known = {f.name for f in fields(self)}
        if name not in known:
            raise InvalidValue("error.no_policy_setting", name=name)
        try:
            number = int(value)
        except (TypeError, ValueError):
            raise InvalidValue("error.not_whole_number", value=value) from None
        minimum = 0 if name in ("max_renewals", "block_days_per_day_late") else 1
        if number < minimum:
            raise InvalidValue("error.policy_minimum", name=name, minimum=minimum)
        return replace(self, **{name: number})


DEFAULT_NAME = "Shelfwise Library"
