"""Forgetting a candidate (a GDPR erasure request).

The candidate's personal data goes: the name becomes "[forgotten]", and the email
addresses, phone, date of birth, address, salary expectation and tags are emptied; their
notes are deleted, and so are messages to them still waiting in the outbox. The record and
its applications, interviews, scorecards, offers and referrals stay, so reports still add
up. The undo history is dropped too, because it holds old copies of the candidate; that
also means a forget can't be undone.
"""

from hirelane.errors import HirelaneError
from hirelane.models import Candidate
from hirelane.services.base import Service

FORGOTTEN = "[forgotten]"


class ForgetService(Service):
    def forget(self, candidate_id: str) -> Candidate:
        row = self.row("candidates", candidate_id, "candidate")
        if row["status"] == "forgotten":
            raise HirelaneError(f"Candidate {candidate_id} has already been forgotten.")
        row.update(
            name=FORGOTTEN,
            emails=[],
            phone="",
            birth_date=None,
            address="",
            salary_expectation=None,
            tags=[],
            status="forgotten",
        )
        self.store.put("candidates", row)
        for note in self.store.find("notes", candidate_id=candidate_id):
            self.store.delete("notes", note["id"])
        for message in self.store.find("outbox", candidate_id=candidate_id):
            if message["status"] != "sent":
                self.store.delete("outbox", message["id"])
        self.publish("candidate.forgotten", candidate_id, candidate_id)
        return Candidate.from_row(row)
