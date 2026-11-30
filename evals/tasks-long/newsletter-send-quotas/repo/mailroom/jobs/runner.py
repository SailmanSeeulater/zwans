"""The job runner (`mailroom run`): sends what is due.

It reads the clock once, then sends every scheduled campaign whose time has come, in
order of scheduled time (then campaign id), each as its own undo step, and then every
autoresponder message that is due, in order of due time (then queue id).
"""

from dataclasses import dataclass, field


@dataclass
class JobReport:
    campaigns_sent: list[str] = field(default_factory=list)
    autoresponders_sent: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"{len(self.campaigns_sent)} campaign(s) sent, "
            f"{len(self.autoresponders_sent)} autoresponder message(s) sent"
        )


def run_jobs(room, now: str | None = None) -> JobReport:
    now = now or room.clock()
    report = JobReport()
    for campaign in room.campaigns.due(now):
        with room.operation(f"send campaign {campaign.id}"):
            room.sender.send_campaign(campaign.id)
        report.campaigns_sent.append(campaign.id)
    with room.operation("autoresponders"):
        report.autoresponders_sent = room.autoresponders.deliver_due(now)
    return report
