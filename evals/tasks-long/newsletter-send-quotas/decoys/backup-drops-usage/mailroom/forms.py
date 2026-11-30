"""The public signup form.

A form post is a dict of strings: `email`, optionally `name`, any `field_<name>` values
for custom fields, and `website`, a honeypot that people never see and bots fill in. The
form never raises for what a visitor typed; it answers with a FormResult whose `code` is
one of:

    subscribed   added (or back) and active
    confirm      added (or back) and waiting for the confirmation link (double opt-in)
    already      the address is already on the list, pending or active; nothing changed
    invalid      the address isn't one; nothing changed
    quota_exceeded  the account has no room for another subscriber; nothing changed

A visitor who had unsubscribed (or bounced) and fills in the form again comes back: active,
or pending on a double opt-in list. Form subscribers have the source "form".
"""

from dataclasses import dataclass

from mailroom import emails, ids
from mailroom.errors import QuotaExceeded
from mailroom.events import Event
from mailroom.models import Subscriber
from mailroom.services.subscribers import clean_fields

MESSAGES = {
    "subscribed": "Thanks, you're on the list.",
    "confirm": "Almost there: check your inbox for a confirmation link.",
    "already": "You're already on the list.",
    "invalid": "That doesn't look like an email address.",
    "quota_exceeded": "This list can't take new subscribers right now.",
}


@dataclass
class FormResult:
    ok: bool
    code: str
    message: str
    subscriber_id: str | None = None

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "code": self.code,
            "message": self.message,
            "subscriber_id": self.subscriber_id,
        }


def result(code: str, subscriber_id: str | None = None) -> FormResult:
    return FormResult(
        code not in ("invalid", "quota_exceeded"), code, MESSAGES[code], subscriber_id
    )


def form_fields(form: dict) -> dict:
    return {
        key.removeprefix("field_"): value
        for key, value in form.items()
        if key.startswith("field_") and value
    }


def submit(room, list_id: str, form: dict) -> FormResult:
    mailing_list = room.lists.get(list_id)
    if form.get("website"):
        return result("subscribed")
    address = str(form.get("email", "")).strip()
    if not emails.is_valid(address):
        return result("invalid")
    pending = mailing_list.double_opt_in
    try:
        return _store(room, mailing_list, address, form, pending)
    except QuotaExceeded:
        return result("quota_exceeded")


def _store(room, mailing_list, address: str, form: dict, pending: bool) -> FormResult:
    list_id = mailing_list.id
    with room.operation("signup form"):
        existing = [
            row
            for row in room.store.find("subscribers", list_id=list_id)
            if emails.key(row["email"]) == emails.key(address)
        ]
        now = room.clock()
        if existing and existing[0]["status"] in ("active", "pending"):
            return result("already", existing[0]["id"])
        if existing:
            subscriber = Subscriber.from_row(existing[0])
            subscriber.unsubscribed_at = None
            subscriber.soft_bounces = 0
        else:
            subscriber = Subscriber(
                id=ids.next_id(room.store, "subscribers"),
                account_id=mailing_list.account_id,
                list_id=list_id,
                email=address,
                name=str(form.get("name", "")).strip(),
                fields=clean_fields(form_fields(form)),
                source="form",
                created_at=now,
            )
        subscriber.status = "pending" if pending else "active"
        subscriber.confirmed_at = None if pending else now
        with room.quotas.adding_subscribers(mailing_list.account_id, 1):
            room.store.put("subscribers", subscriber.to_row())
            room.bus.publish(Event("subscriber.added", subscriber.account_id, subscriber.to_row()))
            if pending:
                room.sender.queue_confirmation(subscriber, mailing_list)
            else:
                room.bus.publish(
                    Event("subscriber.activated", subscriber.account_id, subscriber.to_row())
                )
    return result("confirm" if pending else "subscribed", subscriber.id)
