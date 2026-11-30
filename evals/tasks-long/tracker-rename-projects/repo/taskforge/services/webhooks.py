"""Webhooks: subscriptions and the outbox.

Every event a subscription wants becomes a message in the outbox, written in the same
step as the change itself. Delivering the outbox is a separate job
(taskforge.jobs.dispatcher), so a change never waits on somebody else's server.
"""

import secrets
from urllib.parse import urlparse

from taskforge import ids
from taskforge.errors import InvalidValue, NotFound
from taskforge.events import Event
from taskforge.models import OutboxMessage, Subscription
from taskforge.services.base import Service
from taskforge.services.projects import ProjectService

EVENTS = (
    "project.created",
    "project.updated",
    "project.archived",
    "issue.created",
    "issue.updated",
    "issue.assigned",
    "issue.transitioned",
    "comment.added",
    "milestone.created",
    "milestone.closed",
)


class WebhookService(Service):
    def __init__(self, *args, projects: ProjectService) -> None:
        super().__init__(*args)
        self.projects = projects

    def attach(self) -> None:
        self.bus.subscribe("*", self.on_event)

    # -- subscriptions ------------------------------------------------------------------

    def subscribe(
        self, url: str, events=("*",), project: str | None = None, secret: str | None = None
    ) -> Subscription:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise InvalidValue(f"{url!r} is not an http(s) URL.")
        wanted = []
        for name in list(events) or ["*"]:
            if name != "*" and name not in EVENTS:
                raise InvalidValue(f"Unknown event {name!r}; events are {', '.join(EVENTS)}.")
            if name not in wanted:
                wanted.append(name)
        key = self.projects.get(project).key if project is not None else None
        subscription = Subscription(
            id=ids.next_id(self.store, "subscriptions"),
            url=url,
            events=wanted,
            project=key,
            secret=secret if secret is not None else secrets.token_hex(16),
            created_at=self.clock(),
        )
        self.store.put("subscriptions", subscription.to_row())
        return subscription

    def subscription(self, subscription_id: str) -> Subscription:
        row = self.store.get("subscriptions", subscription_id)
        if row is None:
            raise NotFound("subscription", subscription_id)
        return Subscription.from_row(row)

    def subscriptions(self) -> list[Subscription]:
        return [Subscription.from_row(row) for row in self.store.rows("subscriptions")]

    def unsubscribe(self, subscription_id: str) -> None:
        self.subscription(subscription_id)
        self.store.delete("subscriptions", subscription_id)

    def set_active(self, subscription_id: str, active: bool) -> Subscription:
        subscription = self.subscription(subscription_id)
        subscription.active = active
        self.store.put("subscriptions", subscription.to_row())
        return subscription

    # -- the outbox -------------------------------------------------------------------

    def on_event(self, event: Event) -> None:
        if event.name not in EVENTS:
            return
        for subscription in self.subscriptions():
            if not subscription.wants(event.name):
                continue
            if subscription.project is not None and subscription.project != event.project:
                continue
            self.enqueue(subscription, event)

    def enqueue(self, subscription: Subscription, event: Event) -> OutboxMessage:
        now = self.clock()
        message = OutboxMessage(
            id=ids.next_id(self.store, "outbox"),
            subscription_id=subscription.id,
            event=event.name,
            payload=event.payload,
            created_at=now,
            next_attempt_at=now,
        )
        self.store.put("outbox", message.to_row())
        return message

    def outbox(self, pending_only: bool = False) -> list[OutboxMessage]:
        messages = [OutboxMessage.from_row(row) for row in self.store.rows("outbox")]
        return [m for m in messages if m.pending or not pending_only]

    def save_message(self, message: OutboxMessage) -> None:
        self.store.put("outbox", message.to_row())
