"""Emails to candidates and interviewers, queued in the outbox.

The notifier listens on the bus and queues a message when an interview is scheduled
(to the candidate), when an offer is sent (the offer letter) and when an application is
rejected (unless the candidate has no email address). `jobs/deliver.py` sends them.
"""

from hirelane import ids
from hirelane.clock import Clock
from hirelane.config import Settings
from hirelane.events import Bus, Event
from hirelane.store import Store

TEMPLATES = {
    "invite": ("Your interview with {company}", "Hello {name},\n\nWe'd like to see you on {at}."),
    "reminder": ("Reminder: interview on {at}", "Hello {name},\n\nA reminder of your interview."),
    "offer": ("Your offer from {company}", "Hello {name},\n\nWe're delighted to offer you {job}."),
    "rejection": (
        "Your application to {company}",
        "Hello {name},\n\nThank you for applying for {job}. We won't be taking it further.",
    ),
}


class Notifier:
    def __init__(self, store: Store, clock: Clock, settings: Settings) -> None:
        self.store = store
        self.clock = clock
        self.settings = settings

    def attach(self, bus: Bus) -> None:
        bus.subscribe("interview.scheduled", self._on_interview)
        bus.subscribe("offer.sent", self._on_offer)
        bus.subscribe("application.rejected", self._on_rejected)

    def queue(self, candidate_id: str, template: str, to: str | None = None, **values) -> None:
        candidate = self.store.get("candidates", candidate_id)
        if candidate is None or candidate["status"] == "forgotten":
            return
        address = to or (candidate["emails"][0] if candidate["emails"] else None)
        if address is None:
            return
        subject, body = TEMPLATES[template]
        values = {"company": self.settings.company, "name": candidate["name"], **values}
        row = {
            "id": ids.next_id(self.store, "outbox"),
            "to": address,
            "template": template,
            "subject": subject.format(**values),
            "body": body.format(**values),
            "status": "queued",
            "attempts": 0,
            "created_at": self.clock(),
            "sent_at": None,
            "candidate_id": candidate_id,
        }
        self.store.put("outbox", row)

    def _on_interview(self, event: Event) -> None:
        interview = self.store.get("interviews", event.record_id)
        if interview and event.candidate_id:
            self.queue(event.candidate_id, "invite", at=interview["at"])

    def _on_offer(self, event: Event) -> None:
        offer = self.store.get("offers", event.record_id)
        if offer and event.candidate_id:
            self.queue(event.candidate_id, "offer", job=self._job_title(offer["application_id"]))

    def _on_rejected(self, event: Event) -> None:
        if event.candidate_id:
            self.queue(event.candidate_id, "rejection", job=self._job_title(event.record_id))

    def _job_title(self, application_id: str) -> str:
        application = self.store.get("applications", application_id) or {}
        job = self.store.get("jobs", application.get("job_id", "")) or {}
        return job.get("title", "the role")
