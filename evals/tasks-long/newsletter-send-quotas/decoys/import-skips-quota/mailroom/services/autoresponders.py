"""Autoresponders: a template sent to each new subscriber some minutes after they join.

When a subscriber becomes active (added to a list without double opt-in, or confirming on
one with it) each active autoresponder of the list puts an entry in the queue, due
`delay_minutes` later. The job runner sends the due ones. Imported and copied subscribers
get no autoresponders: they didn't just join.

An entry whose subscriber is no longer active when it falls due is skipped.

Each message counts against the account's monthly limit. The due ones go out one by one
while they fit; the first of an account that doesn't fit, and every later one of that
account, keep waiting for a later run.
"""

from mailroom import clock as clocks
from mailroom import ids
from mailroom.clock import month_of
from mailroom.errors import Invalid, NotFound
from mailroom.events import Event
from mailroom.models import Autoresponder, QueueEntry, Subscriber
from mailroom.services.base import Service


class AutoresponderService(Service):
    def __init__(self, *args, lists, templates, sender, quotas) -> None:
        super().__init__(*args)
        self.lists = lists
        self.templates = templates
        self.sender = sender
        self.quotas = quotas

    def attach(self) -> None:
        self.bus.subscribe("subscriber.activated", self._activated)

    def create(self, list_id: str, template_id: str, delay_minutes: int = 0) -> Autoresponder:
        mailing_list = self.lists.get(list_id)
        template = self.templates.get(template_id)
        if template.account_id != mailing_list.account_id:
            raise Invalid("The template belongs to another account.")
        if delay_minutes < 0:
            raise Invalid("The delay can't be negative.")
        responder = Autoresponder(
            id=ids.next_id(self.store, "autoresponders"),
            account_id=mailing_list.account_id,
            list_id=list_id,
            template_id=template_id,
            delay_minutes=delay_minutes,
        )
        self.store.put("autoresponders", responder.to_row())
        return responder

    def get(self, responder_id: str) -> Autoresponder:
        row = self.store.get("autoresponders", responder_id)
        if row is None:
            raise NotFound("autoresponder", responder_id)
        return Autoresponder.from_row(row)

    def for_list(self, list_id: str) -> list[Autoresponder]:
        return [
            Autoresponder.from_row(row)
            for row in self.store.find("autoresponders", list_id=list_id)
        ]

    def set_active(self, responder_id: str, active: bool) -> Autoresponder:
        responder = self.get(responder_id)
        responder.active = active
        self.store.put("autoresponders", responder.to_row())
        return responder

    def _activated(self, event: Event) -> None:
        subscriber = Subscriber.from_row(event.payload)
        if subscriber.source in ("import", "copy"):
            return
        now = self.clock()
        for responder in self.for_list(subscriber.list_id):
            if not responder.active:
                continue
            entry = QueueEntry(
                id=ids.next_id(self.store, "queue"),
                account_id=subscriber.account_id,
                autoresponder_id=responder.id,
                subscriber_id=subscriber.id,
                due_at=clocks.add_minutes(now, responder.delay_minutes),
            )
            self.store.put("queue", entry.to_row())

    def waiting(self, account_id: str | None = None) -> list[QueueEntry]:
        rows = self.store.find("queue", status="waiting")
        entries = [QueueEntry.from_row(row) for row in rows]
        if account_id is not None:
            entries = [entry for entry in entries if entry.account_id == account_id]
        return entries

    def due(self, now: str) -> list[QueueEntry]:
        entries = [entry for entry in self.waiting() if entry.due_at <= now]
        return sorted(entries, key=lambda e: (e.due_at, ids.sort_key(e.id)))

    def sendable(self, entry: QueueEntry) -> bool:
        row = self.store.get("subscribers", entry.subscriber_id)
        responder_row = self.store.get("autoresponders", entry.autoresponder_id)
        return (
            row is not None
            and row["status"] == "active"
            and bool((responder_row or {}).get("active"))
        )

    def deliver(self, entry: QueueEntry, now: str) -> str | None:
        """Send one due entry; returns the message id, or None if it was skipped."""
        if not self.sendable(entry):
            entry.status = "skipped"
            self.store.put("queue", entry.to_row())
            return None
        row = self.store.get("subscribers", entry.subscriber_id)
        responder_row = self.store.get("autoresponders", entry.autoresponder_id)
        subscriber = Subscriber.from_row(row)
        template = self.templates.get(responder_row["template_id"])
        message = self.sender.send_autoresponder(entry, subscriber, template, now)
        entry.status = "sent"
        entry.message_id = message.id
        self.store.put("queue", entry.to_row())
        return message.id

    def deliver_due(self, now: str) -> list[str]:
        month = month_of(now)
        sent = []
        blocked: set[str] = set()
        before: dict[str, int] = {}
        for entry in self.due(now):
            if entry.account_id in blocked:
                continue
            if self.sendable(entry) and not self.quotas.fits(entry.account_id, month):
                blocked.add(entry.account_id)
                continue
            before.setdefault(entry.account_id, self.quotas.messages_used(entry.account_id, month))
            message_id = self.deliver(entry, now)
            if message_id is not None:
                sent.append(message_id)
        for account_id, used in before.items():
            self.quotas.after_sending(account_id, month, used)
        return sent
