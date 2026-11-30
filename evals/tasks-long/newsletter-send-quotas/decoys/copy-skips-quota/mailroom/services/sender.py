"""The sender: renders messages and puts them in the outbox.

Nothing here talks to a mail server; `jobs/delivery.py` hands the outbox over to the
transport later. Each send reads the clock once, so every message one send queues has the
same `queued_at`.

Kinds of message: "campaign" (one per recipient), "test" (a campaign sent to a few
addresses to check it, subject prefixed with "[Test] "), "autoresponder" and
"confirmation" (the double opt-in email).

Every message but a confirmation counts against the account's monthly limit; a send that
wouldn't fit queues nothing.
"""

from mailroom import emails, ids, render, tokens
from mailroom.clock import month_of
from mailroom.errors import Invalid
from mailroom.models import Campaign, MailingList, Message, QueueEntry, Subscriber, Template
from mailroom.services.base import Service

CONFIRM_SUBJECT = "Please confirm your subscription to {list}"
CONFIRM_BODY = (
    "Hello{greeting},\n\nplease confirm that you want to receive {list} by following this "
    "link:\n{url}\n\nIf you didn't ask for this, ignore this email.\n"
)


class Sender(Service):
    def __init__(self, *args, lists, campaigns, notices, quotas) -> None:
        super().__init__(*args)
        self.lists = lists
        self.campaigns = campaigns
        self.notices = notices
        self.quotas = quotas

    # -- helpers ----------------------------------------------------------------------

    def context(self, subscriber: Subscriber, mailing_list: MailingList) -> dict:
        token = tokens.unsubscribe_token(self.settings.secret, subscriber.id)
        return {
            "name": subscriber.name,
            "email": subscriber.email,
            "field": dict(subscriber.fields),
            "list": mailing_list.name,
            "unsubscribe_url": f"{self.settings.base_url}/u/{token}",
        }

    def _queue(self, message: Message) -> Message:
        message.id = ids.next_id(self.store, "outbox")
        self.store.put("outbox", message.to_row())
        self.quotas.count(message)
        self.emit("message.queued", message.account_id, message.to_row())
        return message

    def _message(
        self,
        account_id: str,
        kind: str,
        to: str,
        subject: str,
        body: str,
        now: str,
        campaign_id: str | None = None,
        subscriber_id: str | None = None,
    ) -> Message:
        return self._queue(
            Message(
                id="",
                account_id=account_id,
                kind=kind,
                to=to,
                subject=subject,
                body=body,
                queued_at=now,
                campaign_id=campaign_id,
                subscriber_id=subscriber_id,
            )
        )

    def _campaign_message(
        self, campaign: Campaign, subscriber: Subscriber, mailing_list: MailingList, now: str
    ) -> Message:
        context = self.context(subscriber, mailing_list)
        return self._message(
            campaign.account_id,
            "campaign",
            subscriber.email,
            render.render(campaign.subject, context),
            render.render(campaign.body, context),
            now,
            campaign_id=campaign.id,
            subscriber_id=subscriber.id,
        )

    # -- campaigns ----------------------------------------------------------------------

    def send_campaign(self, campaign_id: str) -> Campaign:
        campaign = self.campaigns.get(campaign_id)
        if campaign.status not in ("draft", "scheduled"):
            raise Invalid(f"Campaign {campaign.id} is {campaign.status}; it can't be sent.")
        mailing_list = self.lists.get(campaign.list_id)
        audience = self.campaigns.audience(campaign)
        now = self.clock()
        with self.quotas.sending(campaign.account_id, len(audience), month_of(now)):
            for subscriber in audience:
                self._campaign_message(campaign, subscriber, mailing_list, now)
        campaign.status = "sent"
        campaign.sent_at = now
        campaign.recipients = [subscriber.id for subscriber in audience]
        self.campaigns.save(campaign)
        self.notices.post(
            campaign.account_id,
            "campaign.sent",
            {"campaign": campaign.id, "recipients": len(audience)},
        )
        self.emit("campaign.sent", campaign.account_id, campaign.to_row())
        return campaign

    def resend(self, campaign_id: str) -> list[Message]:
        """Send a sent campaign to the subscribers who joined (or came back) since."""
        campaign = self.campaigns.get(campaign_id)
        if campaign.status != "sent":
            raise Invalid(f"Campaign {campaign.id} hasn't been sent yet.")
        mailing_list = self.lists.get(campaign.list_id)
        already = set(campaign.recipients)
        fresh = [s for s in self.campaigns.audience(campaign) if s.id not in already]
        now = self.clock()
        with self.quotas.sending(campaign.account_id, len(fresh), month_of(now)):
            messages = [self._campaign_message(campaign, s, mailing_list, now) for s in fresh]
        campaign.recipients = campaign.recipients + [s.id for s in fresh]
        self.campaigns.save(campaign)
        self.notices.post(
            campaign.account_id,
            "campaign.resent",
            {"campaign": campaign.id, "recipients": len(fresh)},
        )
        return messages

    def send_test(self, campaign_id: str, addresses: list[str]) -> list[Message]:
        campaign = self.campaigns.get(campaign_id)
        if not addresses:
            raise Invalid("Say where to send the test.")
        addresses = emails.unique([emails.check(address) for address in addresses])
        mailing_list = self.lists.get(campaign.list_id)
        now = self.clock()
        with self.quotas.sending(campaign.account_id, len(addresses), month_of(now)):
            messages = [
                self._test_message(campaign, mailing_list, address, now) for address in addresses
            ]
        return messages

    def _test_message(
        self, campaign: Campaign, mailing_list: MailingList, address: str, now: str
    ) -> Message:
        context = {
            "name": "",
            "email": address,
            "field": {},
            "list": mailing_list.name,
            "unsubscribe_url": f"{self.settings.base_url}/u/test",
        }
        return self._message(
            campaign.account_id,
            "test",
            address,
            "[Test] " + render.render(campaign.subject, context),
            render.render(campaign.body, context),
            now,
            campaign_id=campaign.id,
        )

    # -- subscribers --------------------------------------------------------------------

    def queue_confirmation(self, subscriber: Subscriber, mailing_list: MailingList) -> Message:
        token = tokens.confirm_token(self.settings.secret, subscriber.id)
        greeting = f" {subscriber.name}" if subscriber.name else ""
        return self._message(
            subscriber.account_id,
            "confirmation",
            subscriber.email,
            CONFIRM_SUBJECT.format(list=mailing_list.name),
            CONFIRM_BODY.format(
                greeting=greeting,
                list=mailing_list.name,
                url=f"{self.settings.base_url}/c/{token}",
            ),
            self.clock(),
            subscriber_id=subscriber.id,
        )

    def send_autoresponder(
        self, entry: QueueEntry, subscriber: Subscriber, template: Template, now: str
    ) -> Message:
        mailing_list = self.lists.get(subscriber.list_id)
        context = self.context(subscriber, mailing_list)
        return self._message(
            subscriber.account_id,
            "autoresponder",
            subscriber.email,
            render.render(template.subject, context),
            render.render(template.body, context),
            now,
            subscriber_id=subscriber.id,
        )
