"""Bounces reported by the mail transport.

A hard bounce marks the message bounced and every subscriber of the account with that
address "bounced". Soft bounces only count: after `soft_bounce_limit` of them in a row a
subscriber is bounced too. When more than `bounce_alert_rate` of a campaign's messages
have bounced (and at least 20 were sent), the account gets one "bounce.alert" notice for
that campaign.
"""

from mailroom import emails
from mailroom.errors import Invalid, NotFound
from mailroom.models import Message, Subscriber
from mailroom.services.base import Service


class BounceService(Service):
    def __init__(self, *args, index, notices) -> None:
        super().__init__(*args)
        self.index = index
        self.notices = notices

    def _latest_message(self, account_id: str | None, address: str) -> Message | None:
        found = None
        for row in self.store.rows("outbox"):
            if emails.key(row["to"]) != emails.key(address):
                continue
            if account_id is not None and row["account_id"] != account_id:
                continue
            if row["kind"] == "confirmation":
                continue
            found = Message.from_row(row)
        return found

    def record(
        self,
        address: str,
        hard: bool = True,
        account_id: str | None = None,
        message_id: str | None = None,
    ) -> list[Subscriber]:
        if message_id is not None:
            row = self.store.get("outbox", message_id)
            if row is None:
                raise NotFound("message", message_id)
            message = Message.from_row(row)
        else:
            message = self._latest_message(account_id, address)
        if message is None:
            raise Invalid(f"No message was sent to {address}.")
        message.status = "bounced"
        self.store.put("outbox", message.to_row())
        changed = []
        for subscriber_id in self.index.in_account(message.account_id, message.to):
            subscriber = Subscriber.from_row(self.store.get("subscribers", subscriber_id))
            if subscriber.status not in ("active", "pending"):
                continue
            if hard:
                subscriber.status = "bounced"
            else:
                subscriber.soft_bounces += 1
                if subscriber.soft_bounces >= self.settings.soft_bounce_limit:
                    subscriber.status = "bounced"
            self.store.put("subscribers", subscriber.to_row())
            if subscriber.status == "bounced":
                self.emit("subscriber.bounced", subscriber.account_id, subscriber.to_row())
            changed.append(subscriber)
        if message.campaign_id and message.kind == "campaign":
            self._check_rate(message)
        return changed

    def _check_rate(self, message: Message) -> None:
        rows = [
            row
            for row in self.store.find("outbox", campaign_id=message.campaign_id)
            if row["kind"] == "campaign"
        ]
        bounced = sum(1 for row in rows if row["status"] == "bounced")
        if len(rows) < 20 or bounced / len(rows) <= self.settings.bounce_alert_rate:
            return
        already = [
            notice
            for notice in self.notices.for_account(message.account_id, "bounce.alert")
            if notice.data.get("campaign") == message.campaign_id
        ]
        if not already:
            self.notices.post(
                message.account_id,
                "bounce.alert",
                {"campaign": message.campaign_id, "bounced": bounced, "sent": len(rows)},
            )
