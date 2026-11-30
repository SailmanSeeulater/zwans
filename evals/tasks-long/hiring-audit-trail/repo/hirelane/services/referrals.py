"""Referrals: an employee vouching for a candidate, optionally for one job. A referred
candidate whose source is empty gets the source `referral`."""

from hirelane import ids
from hirelane.errors import InvalidValue
from hirelane.models import Referral
from hirelane.services.base import Service
from hirelane.services.candidates import CandidateService
from hirelane.services.jobs import JobService


class ReferralService(Service):
    def __init__(self, *args, candidates: CandidateService, jobs: JobService) -> None:
        super().__init__(*args)
        self.candidates = candidates
        self.jobs = jobs

    def add(self, candidate_id: str, referrer: str, job_id: str | None = None) -> Referral:
        candidate = self.candidates.active_row(candidate_id)
        referrer = referrer.strip()
        if not referrer:
            raise InvalidValue("A referral needs the name of whoever made it.")
        if job_id is not None:
            self.jobs.get(job_id)
        row = {
            "id": ids.next_id(self.store, "referrals"),
            "candidate_id": candidate_id,
            "referrer": referrer,
            "job_id": job_id,
            "at": self.clock(),
        }
        self.store.put("referrals", row)
        if not candidate["source"]:
            candidate["source"] = "referral"
            self.store.put("candidates", candidate)
        self.publish("referral.added", row["id"], candidate_id)
        return Referral.from_row(row)

    def all(self, candidate_id: str | None = None, referrer: str | None = None) -> list[Referral]:
        return [
            Referral.from_row(row)
            for row in self.store.rows("referrals")
            if (candidate_id is None or row["candidate_id"] == candidate_id)
            and (referrer is None or row["referrer"] == referrer)
        ]
