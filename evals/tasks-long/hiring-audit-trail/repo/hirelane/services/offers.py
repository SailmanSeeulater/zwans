"""Offers. An offer starts as a draft; sending it moves its application to `offer`;
accepting it hires the candidate (the application goes to `hired`) and closes the job once
it has as many hires as openings. Declining or withdrawing leaves the application alone.
"""

from hirelane import ids, stages
from hirelane.clock import check_date
from hirelane.errors import HirelaneError, InvalidValue
from hirelane.models import Offer
from hirelane.services.applications import ApplicationService
from hirelane.services.base import Service


class OfferService(Service):
    def __init__(self, *args, applications: ApplicationService) -> None:
        super().__init__(*args)
        self.applications = applications

    def create(self, application_id: str, salary: int, start_date: str) -> Offer:
        application = self.applications.get(application_id)
        if not stages.is_open(application.stage):
            raise HirelaneError(f"Application {application_id} is {application.stage}.")
        if isinstance(salary, bool) or not isinstance(salary, int) or salary <= 0:
            raise InvalidValue("An offer's salary is a whole number above 0.")
        start = check_date(start_date)
        if start is None:
            raise InvalidValue("An offer needs a start date.")
        for other in self.store.find("offers", application_id=application_id):
            if other["status"] in ("draft", "sent"):
                raise HirelaneError(f"Application {application_id} already has offer {other['id']}.")
        row = {
            "id": ids.next_id(self.store, "offers"),
            "application_id": application_id,
            "salary": salary,
            "start_date": start,
            "status": "draft",
            "created_at": self.clock(),
            "sent_at": None,
            "decided_at": None,
        }
        self.store.put("offers", row)
        self.publish("offer.created", row["id"], application.candidate_id)
        return Offer.from_row(row)

    def get(self, offer_id: str) -> Offer:
        return Offer.from_row(self.row("offers", offer_id, "offer"))

    def all(self, application_id: str | None = None) -> list[Offer]:
        return [
            Offer.from_row(row)
            for row in self.store.rows("offers")
            if application_id is None or row["application_id"] == application_id
        ]

    def send(self, offer_id: str) -> Offer:
        row = self._in(offer_id, "draft")
        row["status"] = "sent"
        row["sent_at"] = self.clock()
        self.store.put("offers", row)
        application = self.applications.advance_to(row["application_id"], "offer")
        self.publish("offer.sent", offer_id, application.candidate_id)
        return Offer.from_row(row)

    def accept(self, offer_id: str, jobs) -> Offer:
        row = self._in(offer_id, "sent")
        row["status"] = "accepted"
        row["decided_at"] = self.clock()
        self.store.put("offers", row)
        application = self.applications.hire(row["application_id"])
        jobs.close_if_filled(application.job_id)
        self.publish("offer.accepted", offer_id, application.candidate_id)
        return Offer.from_row(row)

    def decline(self, offer_id: str) -> Offer:
        return self._decide(offer_id, "declined", ("sent",))

    def withdraw(self, offer_id: str) -> Offer:
        return self._decide(offer_id, "withdrawn", ("draft", "sent"))

    def _decide(self, offer_id: str, status: str, allowed: tuple[str, ...]) -> Offer:
        row = self.row("offers", offer_id, "offer")
        if row["status"] not in allowed:
            raise HirelaneError(f"Offer {offer_id} is {row['status']}.")
        row["status"] = status
        row["decided_at"] = self.clock()
        self.store.put("offers", row)
        candidate = self.applications.get(row["application_id"]).candidate_id
        self.publish(f"offer.{status}", offer_id, candidate)
        return Offer.from_row(row)

    def _in(self, offer_id: str, status: str) -> dict:
        row = self.row("offers", offer_id, "offer")
        if row["status"] != status:
            raise HirelaneError(f"Offer {offer_id} is {row['status']}, not {status}.")
        return row
