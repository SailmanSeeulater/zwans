"""Handing the outbox over to the mail transport, and pruning it.

`deliver` passes each queued message, oldest first, to the transport (a callable taking
a Message; the default one just accepts it) and marks it delivered. A transport that
raises leaves the message queued for the next run. `prune` deletes delivered and bounced
messages queued more than some days ago; queued ones always stay.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from mailroom import clock as clocks
from mailroom.models import Message

type Transport = Callable[[Message], None]


def accept(message: Message) -> None:
    return None


@dataclass
class DeliveryReport:
    delivered: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)


def deliver(room, transport: Transport = accept, limit: int | None = None) -> DeliveryReport:
    report = DeliveryReport()
    now = room.clock()
    queued = [Message.from_row(row) for row in room.store.find("outbox", status="queued")]
    for message in queued[:limit]:
        try:
            transport(message)
        except Exception as exc:  # the transport's own errors; try again next time
            report.failed.append((message.id, str(exc)))
            continue
        message.status = "delivered"
        message.delivered_at = now
        room.store.put("outbox", message.to_row())
        report.delivered.append(message.id)
    return report


def prune(room, older_than_days: int) -> int:
    cutoff = clocks.add_days(room.clock(), -older_than_days)
    doomed = [
        row["id"]
        for row in room.store.rows("outbox")
        if row["status"] in ("delivered", "bounced") and row["queued_at"] <= cutoff
    ]
    for key in doomed:
        room.store.delete("outbox", key)
    return len(doomed)


def outbox(room, account_id: str | None = None, status: str | None = None) -> list[Message]:
    rows = room.store.rows("outbox")
    return [
        Message.from_row(row)
        for row in rows
        if (account_id is None or row["account_id"] == account_id)
        and (status is None or row["status"] == status)
    ]
