"""Tags on candidates: lower-case words like `python` or `referral-2026`."""

from hirelane.errors import InvalidValue
from hirelane.models import Candidate
from hirelane.services.base import Service
from hirelane.services.candidates import CandidateService
from hirelane.text import is_tag, normalize_tag


class TagService(Service):
    def __init__(self, *args, candidates: CandidateService) -> None:
        super().__init__(*args)
        self.candidates = candidates

    def add(self, candidate_id: str, tags) -> Candidate:
        row = self.candidates.active_row(candidate_id)
        wanted = [self._tag(tag) for tag in tags]
        merged = sorted(set(row["tags"]) | set(wanted))
        if merged != row["tags"]:
            row["tags"] = merged
            self.store.put("candidates", row)
            self.publish("candidate.tagged", candidate_id, candidate_id, tags=wanted)
        return Candidate.from_row(row)

    def remove(self, candidate_id: str, tags) -> Candidate:
        row = self.candidates.active_row(candidate_id)
        unwanted = {self._tag(tag) for tag in tags}
        kept = [tag for tag in row["tags"] if tag not in unwanted]
        if kept != row["tags"]:
            row["tags"] = kept
            self.store.put("candidates", row)
            self.publish("candidate.untagged", candidate_id, candidate_id, tags=sorted(unwanted))
        return Candidate.from_row(row)

    def tagged(self, tag: str) -> list[Candidate]:
        tag = normalize_tag(tag)
        return [
            Candidate.from_row(row)
            for row in self.store.rows("candidates")
            if tag in row["tags"] and row["status"] != "forgotten"
        ]

    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in self.store.rows("candidates"):
            if row["status"] == "forgotten":
                continue
            for tag in row["tags"]:
                counts[tag] = counts.get(tag, 0) + 1
        return dict(sorted(counts.items()))

    @staticmethod
    def _tag(tag: str) -> str:
        tag = normalize_tag(tag)
        if not is_tag(tag):
            raise InvalidValue(f"{tag!r} is not a tag (lower-case letters, digits and '-').")
        return tag
