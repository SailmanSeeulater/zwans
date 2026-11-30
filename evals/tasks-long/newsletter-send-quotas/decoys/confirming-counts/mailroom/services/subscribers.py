"""Subscribers: adding them, double opt-in, unsubscribing and coming back.

A subscriber belongs to one list; the same address on two lists is two subscribers. On a
list with double opt-in a new subscriber is "pending" until they follow the link in the
confirmation email; elsewhere they are "active" straight away. Becoming active (on adding
or on confirming) starts the list's autoresponders.

Adding and resubscribing count against the account's subscriber limit; confirming doesn't.
"""

from mailroom import emails, ids, tokens
from mailroom.errors import Duplicate, Invalid, NotFound
from mailroom.models import STATUSES, Subscriber
from mailroom.services.base import Service


def clean_tags(tags: list[str] | None) -> list[str]:
    cleaned = []
    for tag in tags or []:
        tag = tag.strip().lower()
        if not tag:
            continue
        if " " in tag:
            raise Invalid(f"Tags are single words: {tag!r}.")
        if tag not in cleaned:
            cleaned.append(tag)
    return sorted(cleaned)


def clean_fields(fields: dict | None) -> dict:
    cleaned = {}
    for name, value in (fields or {}).items():
        name = str(name).strip().lower()
        if not name.isidentifier():
            raise Invalid(f"{name!r} is not a field name.")
        if value in (None, ""):
            continue
        cleaned[name] = str(value)
    return cleaned


class SubscriberService(Service):
    def __init__(self, *args, lists, index, sender, quotas) -> None:
        super().__init__(*args)
        self.lists = lists
        self.index = index
        self.sender = sender
        self.quotas = quotas

    # -- reading ----------------------------------------------------------------------

    def get(self, subscriber_id: str) -> Subscriber:
        row = self.store.get("subscribers", subscriber_id)
        if row is None:
            raise NotFound("subscriber", subscriber_id)
        return Subscriber.from_row(row)

    def for_list(self, list_id: str, status: str | None = None) -> list[Subscriber]:
        self.lists.get(list_id)
        rows = self.store.find("subscribers", list_id=list_id)
        return [
            Subscriber.from_row(row) for row in rows if status is None or row["status"] == status
        ]

    def find(self, list_id: str, address: str) -> Subscriber | None:
        key = self.index.on_list(list_id, address)
        return self.get(key) if key else None

    def by_token(self, token: str, purpose: str) -> Subscriber:
        make = tokens.confirm_token if purpose == "confirm" else tokens.unsubscribe_token
        for row in self.store.rows("subscribers"):
            if tokens.same(make(self.settings.secret, row["id"]), token):
                return Subscriber.from_row(row)
        raise NotFound("link", token)

    # -- adding -----------------------------------------------------------------------

    def add(
        self,
        list_id: str,
        email: str,
        name: str = "",
        fields: dict | None = None,
        tags: list[str] | None = None,
        source: str = "api",
        confirmed: bool = False,
    ) -> Subscriber:
        mailing_list = self.lists.get(list_id)
        email = self._check_new(mailing_list, email)
        with self.quotas.adding_subscribers(mailing_list.account_id, 1):
            return self._create(mailing_list, email, name, fields, tags, source, confirmed)

    def _check_new(self, mailing_list, email: str) -> str:
        email = emails.check(email)
        existing = self.find(mailing_list.id, email)
        if existing is not None:
            raise Duplicate(f"{email} is already on {mailing_list.name} ({existing.status}).")
        return email

    def _create(self, mailing_list, email, name, fields, tags, source, confirmed) -> Subscriber:
        self._check_new(mailing_list, email)
        list_id = mailing_list.id
        pending = mailing_list.double_opt_in and not confirmed
        now = self.clock()
        subscriber = Subscriber(
            id=ids.next_id(self.store, "subscribers"),
            account_id=mailing_list.account_id,
            list_id=list_id,
            email=email,
            name=name.strip(),
            fields=clean_fields(fields),
            tags=clean_tags(tags),
            status="pending" if pending else "active",
            source=source,
            created_at=now,
            confirmed_at=None if pending else now,
        )
        self.store.put("subscribers", subscriber.to_row())
        self.emit("subscriber.added", subscriber.account_id, subscriber.to_row())
        if pending:
            self.sender.queue_confirmation(subscriber, mailing_list)
        else:
            self.emit("subscriber.activated", subscriber.account_id, subscriber.to_row())
        return subscriber

    def add_many(self, list_id: str, entries: list[dict], source: str = "api") -> list[Subscriber]:
        mailing_list = self.lists.get(list_id)
        for entry in entries:
            if not isinstance(entry, dict) or "email" not in entry:
                raise Invalid("Each subscriber needs an email.")
        added = []
        with self.quotas.adding_subscribers(mailing_list.account_id, len(entries)):
            for entry in entries:
                added.append(
                    self._create(
                        mailing_list,
                        emails.check(entry["email"]),
                        entry.get("name", ""),
                        entry.get("fields"),
                        entry.get("tags"),
                        source,
                        False,
                    )
                )
        return added

    # -- changing ---------------------------------------------------------------------

    def update(
        self,
        subscriber_id: str,
        name: str | None = None,
        fields: dict | None = None,
        tags: list[str] | None = None,
    ) -> Subscriber:
        subscriber = self.get(subscriber_id)
        if name is not None:
            subscriber.name = name.strip()
        if fields is not None:
            merged = {**subscriber.fields, **{k: v for k, v in fields.items()}}
            subscriber.fields = clean_fields(merged)
        if tags is not None:
            subscriber.tags = clean_tags(tags)
        self.store.put("subscribers", subscriber.to_row())
        self.emit("subscriber.updated", subscriber.account_id, subscriber.to_row())
        return subscriber

    def tag(self, subscriber_id: str, tags: list[str], remove: bool = False) -> Subscriber:
        subscriber = self.get(subscriber_id)
        wanted = clean_tags(tags)
        if remove:
            subscriber.tags = [tag for tag in subscriber.tags if tag not in wanted]
        else:
            subscriber.tags = clean_tags(subscriber.tags + wanted)
        self.store.put("subscribers", subscriber.to_row())
        return subscriber

    def confirm(self, subscriber_id: str) -> Subscriber:
        subscriber = self.get(subscriber_id)
        if subscriber.status == "active":
            return subscriber
        if subscriber.status != "pending":
            raise Invalid(f"{subscriber.email} can't confirm: they are {subscriber.status}.")
        self.quotas.check_subscribers(subscriber.account_id, 1)
        subscriber.status = "active"
        subscriber.confirmed_at = self.clock()
        self.store.put("subscribers", subscriber.to_row())
        self.emit("subscriber.confirmed", subscriber.account_id, subscriber.to_row())
        self.emit("subscriber.activated", subscriber.account_id, subscriber.to_row())
        return subscriber

    def unsubscribe(self, subscriber_id: str) -> Subscriber:
        subscriber = self.get(subscriber_id)
        if subscriber.status == "unsubscribed":
            return subscriber
        subscriber.status = "unsubscribed"
        subscriber.unsubscribed_at = self.clock()
        self.store.put("subscribers", subscriber.to_row())
        self.emit("subscriber.unsubscribed", subscriber.account_id, subscriber.to_row())
        return subscriber

    def resubscribe(self, subscriber_id: str) -> Subscriber:
        """Bring back someone who unsubscribed or bounced; they are active again."""
        subscriber = self.get(subscriber_id)
        if subscriber.status not in ("unsubscribed", "bounced"):
            raise Invalid(f"{subscriber.email} is {subscriber.status}, not unsubscribed.")
        with self.quotas.adding_subscribers(subscriber.account_id, 1):
            subscriber.status = "active"
            subscriber.unsubscribed_at = None
            subscriber.soft_bounces = 0
            subscriber.confirmed_at = subscriber.confirmed_at or self.clock()
            self.store.put("subscribers", subscriber.to_row())
            self.emit("subscriber.resubscribed", subscriber.account_id, subscriber.to_row())
        return subscriber

    def set_status(self, subscriber_id: str, status: str) -> Subscriber:
        if status not in STATUSES:
            raise Invalid(f"No status {status!r}.")
        subscriber = self.get(subscriber_id)
        subscriber.status = status
        self.store.put("subscribers", subscriber.to_row())
        return subscriber

    def delete(self, subscriber_id: str) -> Subscriber:
        """Forget a subscriber completely, with their waiting autoresponder messages."""
        subscriber = self.get(subscriber_id)
        for row in self.store.find("queue", subscriber_id=subscriber_id):
            self.store.delete("queue", row["id"])
        self.store.delete("subscribers", subscriber_id)
        self.emit("subscriber.deleted", subscriber.account_id, subscriber.to_row())
        return subscriber
