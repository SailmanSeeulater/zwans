"""The records, as dataclasses. Each one converts to and from the plain dict the store keeps.

`from_row` ignores keys it doesn't know, so rows written by a newer release still load.
"""

from dataclasses import asdict, dataclass, field, fields

STATUSES = ("pending", "active", "unsubscribed", "bounced")
CAMPAIGN_STATUSES = ("draft", "scheduled", "sent", "cancelled")
MESSAGE_KINDS = ("campaign", "test", "autoresponder", "confirmation")


class Record:
    @classmethod
    def from_row(cls, row: dict):
        known = {f.name for f in fields(cls)}
        return cls(**{key: value for key, value in row.items() if key in known})

    def to_row(self) -> dict:
        return asdict(self)


@dataclass
class Account(Record):
    id: str
    name: str
    plan: str = "free"
    owner_email: str = ""
    created_at: str = ""
    limits: dict = field(default_factory=dict)


@dataclass
class ApiKey(Record):
    id: str
    account_id: str
    token: str
    label: str = ""
    created_at: str = ""
    revoked: bool = False


@dataclass
class MailingList(Record):
    id: str
    account_id: str
    name: str
    double_opt_in: bool = False
    from_name: str = ""
    from_email: str = ""
    created_at: str = ""


@dataclass
class Subscriber(Record):
    id: str
    account_id: str
    list_id: str
    email: str
    name: str = ""
    fields: dict = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    status: str = "active"
    source: str = "api"
    created_at: str = ""
    confirmed_at: str | None = None
    unsubscribed_at: str | None = None
    soft_bounces: int = 0

    @property
    def counts_as_member(self) -> bool:
        return self.status in ("pending", "active")


@dataclass
class Segment(Record):
    id: str
    account_id: str
    list_id: str
    name: str
    rules: list[str] = field(default_factory=list)
    match: str = "all"


@dataclass
class Template(Record):
    id: str
    account_id: str
    name: str
    subject: str
    body: str
    created_at: str = ""


@dataclass
class Campaign(Record):
    id: str
    account_id: str
    list_id: str
    subject: str
    body: str
    segment_id: str | None = None
    template_id: str | None = None
    status: str = "draft"
    created_at: str = ""
    scheduled_at: str | None = None
    sent_at: str | None = None
    recipients: list[str] = field(default_factory=list)


@dataclass
class Autoresponder(Record):
    id: str
    account_id: str
    list_id: str
    template_id: str
    delay_minutes: int = 0
    active: bool = True


@dataclass
class QueueEntry(Record):
    """One autoresponder message waiting to go out to one subscriber."""

    id: str
    account_id: str
    autoresponder_id: str
    subscriber_id: str
    due_at: str
    status: str = "waiting"
    message_id: str | None = None


@dataclass
class Message(Record):
    id: str
    account_id: str
    kind: str
    to: str
    subject: str
    body: str
    queued_at: str
    campaign_id: str | None = None
    subscriber_id: str | None = None
    status: str = "queued"
    delivered_at: str | None = None


@dataclass
class Notice(Record):
    id: str
    account_id: str
    kind: str
    at: str
    data: dict = field(default_factory=dict)
