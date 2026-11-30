"""How records look in API responses."""

from mailroom.io.json_export import subscriber_dict
from mailroom.models import Account, Campaign, MailingList, Message, Subscriber


def account_view(account: Account, limits: dict[str, int | None]) -> dict:
    return {
        "id": account.id,
        "name": account.name,
        "plan": account.plan,
        "limits": dict(limits),
        "created_at": account.created_at,
    }


def list_view(mailing_list: MailingList, counts: dict[str, int] | None = None) -> dict:
    view = {
        "id": mailing_list.id,
        "name": mailing_list.name,
        "double_opt_in": mailing_list.double_opt_in,
        "from_name": mailing_list.from_name,
        "from_email": mailing_list.from_email,
    }
    if counts is not None:
        view["subscribers"] = counts
    return view


def subscriber_view(subscriber: Subscriber) -> dict:
    view = subscriber_dict(subscriber)
    view["list"] = subscriber.list_id
    return view


def campaign_view(campaign: Campaign) -> dict:
    return {
        "id": campaign.id,
        "list": campaign.list_id,
        "segment": campaign.segment_id,
        "subject": campaign.subject,
        "status": campaign.status,
        "scheduled_at": campaign.scheduled_at,
        "sent_at": campaign.sent_at,
        "recipients": len(campaign.recipients),
    }


def message_view(message: Message) -> dict:
    return {
        "id": message.id,
        "kind": message.kind,
        "to": message.to,
        "subject": message.subject,
        "queued_at": message.queued_at,
        "status": message.status,
    }
