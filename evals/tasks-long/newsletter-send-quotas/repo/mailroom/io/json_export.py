"""Exporting as JSON: one list with its subscribers, or a whole account."""

import json

from mailroom.models import Subscriber


def subscriber_dict(subscriber: Subscriber) -> dict:
    return {
        "id": subscriber.id,
        "email": subscriber.email,
        "name": subscriber.name,
        "status": subscriber.status,
        "tags": list(subscriber.tags),
        "fields": dict(subscriber.fields),
        "source": subscriber.source,
        "joined": subscriber.created_at,
    }


def list_document(room, list_id: str) -> dict:
    mailing_list = room.lists.get(list_id)
    return {
        "list": {
            "id": mailing_list.id,
            "name": mailing_list.name,
            "double_opt_in": mailing_list.double_opt_in,
        },
        "subscribers": [subscriber_dict(s) for s in room.subscribers.for_list(list_id)],
    }


def account_document(room, account_id: str) -> dict:
    account = room.accounts.get(account_id)
    return {
        "account": {"id": account.id, "name": account.name, "plan": account.plan},
        "lists": [list_document(room, lst.id) for lst in room.lists.for_account(account_id)],
        "campaigns": [
            {
                "id": c.id,
                "list": c.list_id,
                "subject": c.subject,
                "status": c.status,
                "sent_at": c.sent_at,
                "recipients": len(c.recipients),
            }
            for c in room.campaigns.for_account(account_id)
        ],
    }


def json_text(document: dict) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"
