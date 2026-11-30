"""Scorecards: an interviewer's verdict on an interview (rating 1-4 and a recommendation).

When an interviewer files two scorecards for one interview by mistake, `merge` keeps the
first: it takes the other's rating and recommendation if the other was filed later, joins
the comments (first, then other, on separate lines) and deletes the other.
"""

from hirelane import ids, stages
from hirelane.errors import HirelaneError, InvalidValue
from hirelane.models import Scorecard
from hirelane.services.base import Service
from hirelane.services.interviews import InterviewService


class ScorecardService(Service):
    def __init__(self, *args, interviews: InterviewService) -> None:
        super().__init__(*args)
        self.interviews = interviews

    def submit(
        self,
        interview_id: str,
        interviewer: str,
        rating: int,
        recommendation: str,
        comments: str = "",
    ) -> Scorecard:
        interview = self.interviews.get(interview_id)
        if interview.status == "cancelled":
            raise HirelaneError(f"Interview {interview_id} was cancelled.")
        if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 4:
            raise InvalidValue("A rating is 1, 2, 3 or 4.")
        if recommendation not in stages.RECOMMENDATIONS:
            raise InvalidValue(
                f"{recommendation!r} is not a recommendation "
                f"({', '.join(stages.RECOMMENDATIONS)})."
            )
        row = {
            "id": ids.next_id(self.store, "scorecards"),
            "interview_id": interview_id,
            "interviewer": interviewer.strip() or interview.interviewer,
            "rating": rating,
            "recommendation": recommendation,
            "comments": comments.strip(),
            "submitted_at": self.clock(),
        }
        self.store.put("scorecards", row)
        candidate = self.interviews.applications.get(interview.application_id).candidate_id
        self.publish("scorecard.submitted", row["id"], candidate)
        return Scorecard.from_row(row)

    def get(self, scorecard_id: str) -> Scorecard:
        return Scorecard.from_row(self.row("scorecards", scorecard_id, "scorecard"))

    def all(self, interview_id: str | None = None) -> list[Scorecard]:
        rows = self.store.rows("scorecards")
        return [
            Scorecard.from_row(row)
            for row in rows
            if interview_id is None or row["interview_id"] == interview_id
        ]

    def merge(self, keep_id: str, other_id: str) -> Scorecard:
        if keep_id == other_id:
            raise HirelaneError("Can't merge a scorecard into itself.")
        keep = self.row("scorecards", keep_id, "scorecard")
        other = self.row("scorecards", other_id, "scorecard")
        if keep["interview_id"] != other["interview_id"]:
            raise HirelaneError("Only scorecards for the same interview can be merged.")
        if other["submitted_at"] > keep["submitted_at"]:
            keep["rating"] = other["rating"]
            keep["recommendation"] = other["recommendation"]
        keep["comments"] = "\n".join(
            text for text in (keep["comments"], other["comments"]) if text
        )
        self.store.put("scorecards", keep)
        self.store.delete("scorecards", other_id)
        interview = self.interviews.get(keep["interview_id"])
        candidate = self.interviews.applications.get(interview.application_id).candidate_id
        self.publish("scorecard.merged", keep_id, candidate, merged=other_id)
        return Scorecard.from_row(keep)
