"""The records, as read-only snapshots of the rows in the store.

Services work on the rows (plain dicts); everything they hand out is one of these
dataclasses, made with `from_row`. `to_dict` gives the row back, which is also what
`--json` prints.
"""

from dataclasses import asdict, dataclass, field, fields


class Record:
    @classmethod
    def from_row(cls, row: dict):
        names = {f.name for f in fields(cls)}  # type: ignore[arg-type]
        return cls(**{key: value for key, value in row.items() if key in names})

    def to_dict(self) -> dict:
        return asdict(self)  # type: ignore[call-overload]


@dataclass(frozen=True)
class Job(Record):
    id: str
    title: str
    department: str = ""
    location: str = ""
    openings: int = 1
    hiring_manager: str = ""
    status: str = "open"
    opened_at: str = ""
    closed_at: str | None = None

    @property
    def is_open(self) -> bool:
        return self.status == "open"


@dataclass(frozen=True)
class Candidate(Record):
    id: str
    name: str
    emails: list[str] = field(default_factory=list)
    phone: str = ""
    birth_date: str | None = None
    address: str = ""
    salary_expectation: int | None = None
    source: str = ""
    tags: list[str] = field(default_factory=list)
    status: str = "active"
    created_at: str = ""

    @property
    def primary_email(self) -> str | None:
        return self.emails[0] if self.emails else None

    @property
    def forgotten(self) -> bool:
        return self.status == "forgotten"


@dataclass(frozen=True)
class StageChange:
    stage: str
    at: str


@dataclass(frozen=True)
class Application(Record):
    id: str
    candidate_id: str
    job_id: str
    stage: str = "applied"
    history: list[dict] = field(default_factory=list)
    applied_at: str = ""
    reject_reason: str = ""

    def stage_changes(self) -> list[StageChange]:
        return [StageChange(change["stage"], change["at"]) for change in self.history]

    @property
    def entered_stage_at(self) -> str:
        return self.history[-1]["at"] if self.history else self.applied_at


@dataclass(frozen=True)
class Interview(Record):
    id: str
    application_id: str
    interviewer: str
    at: str
    duration: int = 60
    kind: str = "onsite"
    status: str = "scheduled"
    reminded_at: str | None = None


@dataclass(frozen=True)
class Scorecard(Record):
    id: str
    interview_id: str
    interviewer: str
    rating: int
    recommendation: str
    comments: str = ""
    submitted_at: str = ""


@dataclass(frozen=True)
class Offer(Record):
    id: str
    application_id: str
    salary: int
    start_date: str
    status: str = "draft"
    created_at: str = ""
    sent_at: str | None = None
    decided_at: str | None = None


@dataclass(frozen=True)
class Note(Record):
    id: str
    candidate_id: str
    text: str
    at: str = ""
    edited_at: str | None = None


@dataclass(frozen=True)
class Referral(Record):
    id: str
    candidate_id: str
    referrer: str
    job_id: str | None = None
    at: str = ""


@dataclass(frozen=True)
class OutboxMessage(Record):
    id: str
    to: str
    template: str
    subject: str
    body: str
    status: str = "queued"
    attempts: int = 0
    created_at: str = ""
    sent_at: str | None = None
    candidate_id: str | None = None


@dataclass(frozen=True)
class AuditEntry:
    """One line of the audit trail: one record changed by one operation."""

    seq: int
    op: int
    at: str
    actor: str
    action: str
    record_type: str
    record_id: str
    candidate: str | None
    change: str
    diff: dict

    @classmethod
    def from_dict(cls, data: dict) -> "AuditEntry":
        names = {f.name for f in fields(cls)}
        return cls(**{key: value for key, value in data.items() if key in names})

    def to_dict(self) -> dict:
        return asdict(self)
