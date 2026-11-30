"""Interviews. Scheduling one moves its application forward to `interview` if it was
earlier in the pipeline. An interviewer can't be in two scheduled interviews at once."""

from hirelane import ids, stages
from hirelane.clock import add_minutes, check_time
from hirelane.errors import Conflict, HirelaneError, InvalidValue
from hirelane.models import Interview
from hirelane.services.applications import ApplicationService
from hirelane.services.base import Service


class InterviewService(Service):
    def __init__(self, *args, applications: ApplicationService) -> None:
        super().__init__(*args)
        self.applications = applications

    def schedule(
        self,
        application_id: str,
        at: str,
        interviewer: str,
        kind: str = "onsite",
        duration: int = 60,
    ) -> Interview:
        application = self.applications.get(application_id)
        if not stages.is_open(application.stage):
            raise HirelaneError(f"Application {application_id} is {application.stage}.")
        interviewer = interviewer.strip()
        if not interviewer:
            raise InvalidValue("An interview needs an interviewer.")
        if kind not in stages.INTERVIEW_KINDS:
            raise InvalidValue(f"{kind!r} is not a kind of interview.")
        if isinstance(duration, bool) or not isinstance(duration, int) or duration < 5:
            raise InvalidValue("An interview lasts at least 5 minutes.")
        at = check_time(at)
        self._check_diary(interviewer, at, duration)
        row = {
            "id": ids.next_id(self.store, "interviews"),
            "application_id": application_id,
            "interviewer": interviewer,
            "at": at,
            "duration": duration,
            "kind": kind,
            "status": "scheduled",
            "reminded_at": None,
        }
        self.store.put("interviews", row)
        self.applications.advance_to(application_id, "interview")
        self.publish("interview.scheduled", row["id"], application.candidate_id)
        return Interview.from_row(row)

    def get(self, interview_id: str) -> Interview:
        return Interview.from_row(self.row("interviews", interview_id, "interview"))

    def all(
        self, application_id: str | None = None, interviewer: str | None = None
    ) -> list[Interview]:
        rows = self.store.rows("interviews")
        return sorted(
            (
                Interview.from_row(row)
                for row in rows
                if (application_id is None or row["application_id"] == application_id)
                and (interviewer is None or row["interviewer"] == interviewer)
            ),
            key=lambda interview: (interview.at, ids.sort_key(interview.id)),
        )

    def reschedule(self, interview_id: str, at: str) -> Interview:
        row = self._scheduled(interview_id)
        at = check_time(at)
        self._check_diary(row["interviewer"], at, row["duration"], ignore=interview_id)
        row["at"] = at
        row["reminded_at"] = None
        self.store.put("interviews", row)
        self.publish("interview.rescheduled", interview_id, self._candidate(row))
        return Interview.from_row(row)

    def cancel(self, interview_id: str) -> Interview:
        row = self._scheduled(interview_id)
        row["status"] = "cancelled"
        self.store.put("interviews", row)
        self.publish("interview.cancelled", interview_id, self._candidate(row))
        return Interview.from_row(row)

    def complete(self, interview_id: str) -> Interview:
        row = self._scheduled(interview_id)
        row["status"] = "done"
        self.store.put("interviews", row)
        self.publish("interview.done", interview_id, self._candidate(row))
        return Interview.from_row(row)

    def _scheduled(self, interview_id: str) -> dict:
        row = self.row("interviews", interview_id, "interview")
        if row["status"] != "scheduled":
            raise HirelaneError(f"Interview {interview_id} is {row['status']}.")
        return row

    def _candidate(self, row: dict) -> str:
        return self.applications.get(row["application_id"]).candidate_id

    def _check_diary(self, interviewer: str, at: str, duration: int, ignore: str = "") -> None:
        end = add_minutes(at, duration)
        for other in self.store.find("interviews", interviewer=interviewer, status="scheduled"):
            if other["id"] == ignore:
                continue
            other_end = add_minutes(other["at"], other["duration"])
            if other["at"] < end and at < other_end:
                raise Conflict(f"{interviewer} already has interview {other['id']} then.")
