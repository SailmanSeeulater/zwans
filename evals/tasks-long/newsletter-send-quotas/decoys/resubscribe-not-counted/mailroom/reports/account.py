"""The account report: one account at a glance.

    {"account": "a1", "name": "...", "plan": "free", "limits": {...},
     "lists": 2,
     "subscribers": {"pending": 3, "active": 120, "unsubscribed": 9, "bounced": 1},
     "campaigns": {"draft": 1, "scheduled": 0, "sent": 7, "cancelled": 0},
     "messages_by_month": {"2026-03": {"campaign": 840, "test": 3, ...}, ...}}

`messages_by_month` counts what is in the outbox now, by the month it was queued;
`usage` is `room.usage(account_id)`, what counts against the limits.
"""

from mailroom import clock as clocks
from mailroom.models import CAMPAIGN_STATUSES, MESSAGE_KINDS, STATUSES
from mailroom.plans import describe
from mailroom.reports.tables import number, table


def account_report(room, account_id: str) -> dict:
    account = room.accounts.get(account_id)
    subscribers = {status: 0 for status in STATUSES}
    for row in room.store.find("subscribers", account_id=account_id):
        subscribers[row["status"]] = subscribers.get(row["status"], 0) + 1
    campaigns = {status: 0 for status in CAMPAIGN_STATUSES}
    for row in room.store.find("campaigns", account_id=account_id):
        campaigns[row["status"]] = campaigns.get(row["status"], 0) + 1
    by_month: dict[str, dict[str, int]] = {}
    for row in room.store.find("outbox", account_id=account_id):
        month = by_month.setdefault(
            clocks.month_of(row["queued_at"]), {kind: 0 for kind in MESSAGE_KINDS}
        )
        month[row["kind"]] = month.get(row["kind"], 0) + 1
    return {
        "account": account.id,
        "name": account.name,
        "plan": account.plan,
        "limits": room.limits(account_id),
        "lists": len(room.store.find("lists", account_id=account_id)),
        "subscribers": subscribers,
        "campaigns": campaigns,
        "messages_by_month": dict(sorted(by_month.items())),
        "usage": room.usage(account_id),
    }


def render_account_report(report: dict) -> list[str]:
    lines = [f"{report['name']}  [{report['account']}]  plan {report['plan']}"]
    limits = report["limits"]
    lines.append(
        "limits: "
        + ", ".join(f"{name.replace('_', ' ')} {describe(limits[name])}" for name in limits)
    )
    usage = report["usage"]
    lines.append(
        f"usage {usage['period']}: "
        f"subscribers {number(usage['subscribers']['used'])} of "
        f"{describe(usage['subscribers']['allowed'])}, "
        f"messages {number(usage['messages']['used'])} of "
        f"{describe(usage['messages']['allowed'])}"
    )
    lines.append(f"lists: {report['lists']}")
    lines.append(
        "subscribers: "
        + ", ".join(f"{number(n)} {status}" for status, n in report["subscribers"].items())
    )
    lines.append(
        "campaigns: "
        + ", ".join(f"{number(n)} {status}" for status, n in report["campaigns"].items())
    )
    if report["messages_by_month"]:
        rows = [
            [month, *(number(kinds.get(kind, 0)) for kind in MESSAGE_KINDS)]
            for month, kinds in report["messages_by_month"].items()
        ]
        lines += table(["month", *MESSAGE_KINDS], rows)
    return lines
