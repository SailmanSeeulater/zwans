"""Bringing data files written by older releases up to date.

Version 1 (mailroom 0.x) held a single account at the top of the file, kept each table as
a list, and kept each list's subscribers inside the list ("members", with the statuses
"subscribed" and "unconfirmed" for today's "active" and "pending"); the sent messages were
a list called "sent". It had no segments, autoresponders or notices. Version 2 had no
message counts; they are rebuilt from its outbox. Version 3 is today's format.
"""

import copy

from mailroom.errors import StoreError

FORMAT_VERSION = 3

V1_STATUSES = {
    "subscribed": "active",
    "unconfirmed": "pending",
    "unsubscribed": "unsubscribed",
    "bounced": "bounced",
}


def upgrade(document: dict) -> dict:
    if document.get("format", "mailroom") != "mailroom":
        raise StoreError("Not a mailroom data file.")
    version = document.get("version", 1)
    if not isinstance(version, int) or version < 1:
        raise StoreError(f"Unknown data file version {version!r}.")
    if version > FORMAT_VERSION:
        raise StoreError(
            f"This data file is version {version}; this mailroom reads up to {FORMAT_VERSION}."
        )
    data = copy.deepcopy(document)
    if version == 1:
        data = _from_v1(data)
    if version <= 2:
        data = _from_v2(data)
    return data


def _from_v2(old: dict) -> dict:
    """Count every message in the outbox but confirmations, by account and month."""
    tables = dict(old.get("tables", {}))
    usage: dict[str, dict] = {}
    for row in tables.get("outbox", {}).values():
        if row.get("kind") == "confirmation":
            continue
        month = row["queued_at"][:7]
        key = f"{row['account_id']}:{month}"
        entry = usage.setdefault(
            key, {"id": key, "account_id": row["account_id"], "month": month, "messages": 0}
        )
        entry["messages"] += 1
    tables["usage"] = usage
    return {**old, "version": 3, "tables": tables}


def _keyed(rows: list[dict]) -> dict[str, dict]:
    return {row["id"]: row for row in rows}


def _from_v1(old: dict) -> dict:
    account_id = "a1"
    header = old.get("account", {})
    account = {
        "id": account_id,
        "name": header.get("name", "My account"),
        "plan": header.get("plan", "free"),
        "owner_email": header.get("owner_email", ""),
        "created_at": header.get("created_at", ""),
    }
    keys = []
    for row in old.get("keys", []):
        keys.append(
            {
                "id": row["id"],
                "account_id": account_id,
                "token": row["token"],
                "label": row.get("label", ""),
                "created_at": row.get("created_at", ""),
                "revoked": row.get("revoked", False),
            }
        )
    lists = []
    subscribers = []
    for row in old.get("lists", []):
        members = row.get("members", [])
        lists.append(
            {
                "id": row["id"],
                "account_id": account_id,
                "name": row["name"],
                "double_opt_in": row.get("double_opt_in", False),
                "from_name": row.get("from_name", ""),
                "from_email": row.get("from_email", ""),
                "created_at": row.get("created_at", ""),
            }
        )
        for member in members:
            status = V1_STATUSES.get(member.get("status", "subscribed"), "active")
            subscribers.append(
                {
                    "id": member["id"],
                    "account_id": account_id,
                    "list_id": row["id"],
                    "email": member["email"],
                    "name": member.get("name", ""),
                    "fields": member.get("fields", {}),
                    "tags": member.get("tags", []),
                    "status": status,
                    "source": member.get("source", "api"),
                    "created_at": member.get("joined", ""),
                    "confirmed_at": member.get("joined") if status == "active" else None,
                    "unsubscribed_at": member.get("left"),
                    "soft_bounces": 0,
                }
            )
    templates = [dict(row, account_id=account_id) for row in old.get("templates", [])]
    campaigns = []
    for row in old.get("campaigns", []):
        campaigns.append(
            {
                "id": row["id"],
                "account_id": account_id,
                "list_id": row["list"],
                "subject": row["subject"],
                "body": row.get("body", ""),
                "segment_id": None,
                "template_id": row.get("template"),
                "status": row.get("status", "draft"),
                "created_at": row.get("created_at", ""),
                "scheduled_at": row.get("scheduled_at"),
                "sent_at": row.get("sent_at"),
                "recipients": row.get("recipients", []),
            }
        )
    outbox = []
    for row in old.get("sent", []):
        outbox.append(
            {
                "id": row["id"],
                "account_id": account_id,
                "kind": row.get("kind", "campaign"),
                "to": row["to"],
                "subject": row.get("subject", ""),
                "body": row.get("body", ""),
                "queued_at": row["at"],
                "campaign_id": row.get("campaign"),
                "subscriber_id": row.get("member"),
                "status": "delivered",
                "delivered_at": row["at"],
            }
        )
    tables = {
        "accounts": {account_id: account},
        "keys": _keyed(keys),
        "lists": _keyed(lists),
        "subscribers": _keyed(subscribers),
        "segments": {},
        "templates": _keyed(templates),
        "campaigns": _keyed(campaigns),
        "autoresponders": {},
        "queue": {},
        "outbox": _keyed(outbox),
        "notices": {},
    }
    return {"format": "mailroom", "version": 2, "tables": tables, "undo": []}
