"""Applications: a candidate applying for a job, and its way through the pipeline.

Rejecting or withdrawing an application also cancels its scheduled interviews and
withdraws its open offers (draft or sent), in the same step.
"""

from hirelane import ids, stages
from hirelane.errors import Conflict, HirelaneError
from hirelane.models import Application
from hirelane.services.base import Service
from hirelane.services.candidates import CandidateService
from hirelane.services.jobs import JobService


class ApplicationService(Service):
    def __init__(self, *args, candidates: CandidateService, jobs: JobService) -> None:
        super().__init__(*args)
        self.candidates = candidates
        self.jobs = jobs

    def create(self, candidate_id: str, job_id: str) -> Application:
        self.candidates.active_row(candidate_id)
        job = self.jobs.get(job_id)
        if not job.is_open:
            raise HirelaneError(f"Job {job_id} is closed.")
        if self.store.find("applications", candidate_id=candidate_id, job_id=job_id):
            raise Conflict(f"Candidate {candidate_id} has already applied for {job_id}.")
        now = self.clock()
        row = {
            "id": ids.next_id(self.store, "applications"),
            "candidate_id": candidate_id,
            "job_id": job_id,
            "stage": "applied",
            "history": [{"stage": "applied", "at": now}],
            "applied_at": now,
            "reject_reason": "",
        }
        self.store.put("applications", row)
        self.publish("application.created", row["id"], candidate_id, job_id=job_id)
        return Application.from_row(row)

    def get(self, application_id: str) -> Application:
        return Application.from_row(self.row("applications", application_id, "application"))

    def all(
        self, candidate_id: str | None = None, job_id: str | None = None, stage: str | None = None
    ) -> list[Application]:
        match = {}
        if candidate_id is not None:
            match["candidate_id"] = candidate_id
        if job_id is not None:
            match["job_id"] = job_id
        if stage is not None:
            match["stage"] = stages.check_stage(stage)
        return [Application.from_row(row) for row in self.store.find("applications", **match)]

    def move(self, application_id: str, stage: str) -> Application:
        row = self.row("applications", application_id, "application")
        stages.check_move(row["stage"], stage)
        if row["stage"] == stage:
            return Application.from_row(row)
        return self._enter(row, stage)

    def advance_to(self, application_id: str, stage: str) -> Application:
        """Move forward to `stage` if the application is earlier in the pipeline."""
        row = self.row("applications", application_id, "application")
        if stages.is_open(row["stage"]) and stages.rank(row["stage"]) < stages.rank(stage):
            return self._enter(row, stage)
        return Application.from_row(row)

    def hire(self, application_id: str) -> Application:
        row = self.row("applications", application_id, "application")
        if not stages.is_open(row["stage"]):
            raise HirelaneError(f"Application {application_id} is already {row['stage']}.")
        return self._enter(row, "hired")

    def reject(self, application_id: str, reason: str = "") -> Application:
        row = self.row("applications", application_id, "application")
        if not stages.is_open(row["stage"]):
            raise HirelaneError(f"Application {application_id} is already {row['stage']}.")
        row["reject_reason"] = reason.strip()
        self._close_dependents(application_id)
        return self._enter(row, "rejected")

    def withdraw(self, application_id: str) -> Application:
        row = self.row("applications", application_id, "application")
        if not stages.is_open(row["stage"]):
            raise HirelaneError(f"Application {application_id} is already {row['stage']}.")
        self._close_dependents(application_id)
        return self._enter(row, "withdrawn")

    def _enter(self, row: dict, stage: str) -> Application:
        old = row["stage"]
        row["stage"] = stage
        row["history"].append({"stage": stage, "at": self.clock()})
        self.store.put("applications", row)
        self.publish(
            "application.moved", row["id"], row["candidate_id"], old=old, new=stage
        )
        if stage == "rejected":
            self.publish("application.rejected", row["id"], row["candidate_id"])
        return Application.from_row(row)

    def _close_dependents(self, application_id: str) -> None:
        for interview in self.store.find("interviews", application_id=application_id):
            if interview["status"] == "scheduled":
                interview["status"] = "cancelled"
                self.store.put("interviews", interview)
        for offer in self.store.find("offers", application_id=application_id):
            if offer["status"] in ("draft", "sent"):
                offer["status"] = "withdrawn"
                offer["decided_at"] = self.clock()
                self.store.put("offers", offer)
