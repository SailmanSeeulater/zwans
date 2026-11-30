"""Sending the outbox.

`deliver(hl, send)` hands every queued message to `send(message)`; a message whose send
raises is tried again on the next run, and marked `failed` after `max_attempts` tries.
The CLI's sender appends each message to `outbox.log` next to the data file (a real
installation plugs in SMTP here).
"""

from collections.abc import Callable
from pathlib import Path

from hirelane.models import OutboxMessage

type Sender = Callable[[OutboxMessage], None]


def deliver(hl, send: Sender) -> dict[str, int]:
    counts = {"sent": 0, "retry": 0, "failed": 0}
    for row in hl.store.find("outbox", status="queued"):
        row["attempts"] += 1
        try:
            send(OutboxMessage.from_row(row))
        except Exception:
            if row["attempts"] >= hl.settings.max_attempts:
                row["status"] = "failed"
                counts["failed"] += 1
            else:
                counts["retry"] += 1
        else:
            row["status"] = "sent"
            row["sent_at"] = hl.clock()
            counts["sent"] += 1
        hl.store.put("outbox", row)
    return counts


def file_sender(path: Path) -> Sender:
    def send(message: OutboxMessage) -> None:
        with path.open("a", encoding="utf-8") as log:
            log.write(f"To: {message.to}\nSubject: {message.subject}\n\n{message.body}\n\n")

    return send
