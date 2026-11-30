"""The job runner (`mailroom run`): sends what is due.

It reads the clock once, then sends every scheduled campaign whose time has come, in
order of scheduled time (then campaign id), each as its own undo step, and then every
autoresponder message that is due, in order of due time (then queue id).

A campaign that doesn't fit the account's monthly messages stays scheduled; the runner
posts a "quota.exceeded" notice and tries again next time. Autoresponder messages that
don't fit keep waiting.
"""

from dataclasses import dataclass, field

from mailroom.errors import QuotaExceeded


@dataclass
class JobReport:
    campaigns_sent: list[str] = field(default_factory=list)
    autoresponders_sent: list[str] = field(default_factory=list)
    campaigns_held: list[str] = field(default_factory=list)
    autoresponders_waiting: int = 0

    def summary(self) -> str:
        text = (
            f"{len(self.campaigns_sent)} campaign(s) sent, "
            f"{len(self.autoresponders_sent)} autoresponder message(s) sent"
        )
        if self.campaigns_held:
            text += f", {len(self.campaigns_held)} campaign(s) held"
        if self.autoresponders_waiting:
            text += f", {self.autoresponders_waiting} autoresponder message(s) waiting"
        return text


def run_jobs(room, now: str | None = None) -> JobReport:
    now = now or room.clock()
    report = JobReport()
    for campaign in room.campaigns.due(now):
        try:
            with room.operation(f"send campaign {campaign.id}"):
                room.sender.send_campaign(campaign.id)
        except QuotaExceeded as refused:
            room.notices.post(
                campaign.account_id,
                "quota.exceeded",
                {
                    "limit": refused.limit,
                    "used": refused.used,
                    "allowed": refused.allowed,
                    "requested": refused.requested,
                    "campaign": campaign.id,
                },
            )
            report.campaigns_held.append(campaign.id)
            continue
        report.campaigns_sent.append(campaign.id)
    with room.operation("autoresponders"):
        report.autoresponders_sent = room.autoresponders.deliver_due(now)
    report.autoresponders_waiting = len(room.autoresponders.due(now))
    return report
