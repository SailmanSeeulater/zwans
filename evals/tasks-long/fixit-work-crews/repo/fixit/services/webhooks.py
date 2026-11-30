"""Webhook subscriptions and the outbox.

A subscription names a URL, the events it wants ("*" for all) and optionally one
technician, in which case it only gets events about that technician. Every event puts
one message per interested subscription in the outbox, in the same operation as the
change; jobs/dispatcher.py delivers them later.
"""

import secrets

from fixit import ids
from fixit.errors import NotFound, ValidationError
from fixit.events import Event
from fixit.models import OutboxMessage, Subscription
from fixit.services.base import Service

EVENTS = (
    "order.created",
    "order.updated",
    "order.assigned",
    "order.status_changed",
    "order.escalated",
    "visit.scheduled",
    "visit.rescheduled",
    "visit.completed",
    "visit.cancelled",
    "technician.created",
    "technician.updated",
    "technician.deactivated",
)


class WebhookService(Service):
    def attach(self) -> None:
        self.bus.subscribe("*", self._on_event)

    def subscribe(self, url: str, events, technician_id: str | None = None) -> Subscription:
        url = (url or "").strip()
        if not url.startswith(("http://", "https://")):
            raise ValidationError(f"{url!r} is not an http(s) URL.")
        events = [events] if isinstance(events, str) else list(events)
        if not events:
            raise ValidationError("Subscribe to at least one event (or '*').")
        for name in events:
            if name != "*" and name not in EVENTS:
                raise ValidationError(f"{name!r} is not an event.")
        if technician_id is not None and not self.store.has("technicians", technician_id):
            raise NotFound("technician", technician_id)
        subscription = Subscription(
            id=ids.next_id(self.store, "subscriptions"),
            url=url,
            events=events,
            technician_id=technician_id,
            secret=secrets.token_hex(16),
        )
        self.store.put("subscriptions", subscription.to_row())
        return subscription

    def unsubscribe(self, subscription_id: str) -> None:
        if not self.store.has("subscriptions", subscription_id):
            raise NotFound("subscription", subscription_id)
        self.store.delete("subscriptions", subscription_id)

    def all(self) -> list[Subscription]:
        return [Subscription.from_row(row) for row in self.store.rows("subscriptions")]

    def outbox(self, status: str | None = None) -> list[OutboxMessage]:
        rows = self.store.rows("outbox")
        if status is not None:
            rows = [row for row in rows if row["status"] == status]
        return [OutboxMessage.from_row(row) for row in rows]

    def _wants(self, subscription: Subscription, event: Event) -> bool:
        if not subscription.active:
            return False
        if "*" not in subscription.events and event.name not in subscription.events:
            return False
        if subscription.technician_id is not None:
            return subscription.technician_id in event.technician_ids
        return True

    def _on_event(self, event: Event) -> None:
        if event.name not in EVENTS:
            return
        for subscription in self.all():
            if self._wants(subscription, event):
                message = OutboxMessage(
                    id=ids.next_id(self.store, "outbox"),
                    subscription_id=subscription.id,
                    event=event.name,
                    payload=event.payload,
                    created_at=self.clock(),
                )
                self.store.put("outbox", message.to_row())
