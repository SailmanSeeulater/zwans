"""The campaign report: what happened to one campaign's messages.

    {"campaign": "c1", "subject": "...", "status": "sent", "sent_at": "...",
     "recipients": 120, "delivered": 118, "bounced": 2, "queued": 0,
     "unsubscribed": 3, "bounce_rate": 0.0167}

`unsubscribed` counts recipients who unsubscribed after the campaign was sent.
"""

from mailroom.reports.tables import number, percent, table


def campaign_report(room, campaign_id: str) -> dict:
    campaign = room.campaigns.get(campaign_id)
    messages = [
        row
        for row in room.store.find("outbox", campaign_id=campaign_id)
        if row["kind"] == "campaign"
    ]
    statuses = {"queued": 0, "delivered": 0, "bounced": 0}
    for row in messages:
        statuses[row["status"]] = statuses.get(row["status"], 0) + 1
    unsubscribed = 0
    for subscriber_id in campaign.recipients:
        row = room.store.get("subscribers", subscriber_id)
        if (
            row
            and row["status"] == "unsubscribed"
            and campaign.sent_at
            and (row.get("unsubscribed_at") or "") >= campaign.sent_at
        ):
            unsubscribed += 1
    sent = len(messages)
    return {
        "campaign": campaign.id,
        "subject": campaign.subject,
        "status": campaign.status,
        "sent_at": campaign.sent_at,
        "recipients": len(campaign.recipients),
        "delivered": statuses["delivered"],
        "bounced": statuses["bounced"],
        "queued": statuses["queued"],
        "unsubscribed": unsubscribed,
        "bounce_rate": round(statuses["bounced"] / sent, 4) if sent else 0.0,
    }


def render_campaign_report(report: dict) -> list[str]:
    lines = [f"{report['campaign']}  {report['subject']}  ({report['status']})"]
    if report["sent_at"]:
        lines.append(f"sent {report['sent_at']}")
    rows = [
        ["recipients", number(report["recipients"]), ""],
        [
            "delivered",
            number(report["delivered"]),
            percent(report["delivered"], report["recipients"]),
        ],
        ["bounced", number(report["bounced"]), percent(report["bounced"], report["recipients"])],
        ["queued", number(report["queued"]), ""],
        [
            "unsubscribed",
            number(report["unsubscribed"]),
            percent(report["unsubscribed"], report["recipients"]),
        ],
    ]
    return lines + table(["", "count", "share"], rows)
