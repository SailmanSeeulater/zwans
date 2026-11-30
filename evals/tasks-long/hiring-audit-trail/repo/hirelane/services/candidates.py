"""Candidates: the people who apply. Two active candidates never share an email address."""

from hirelane import ids
from hirelane.clock import check_date
from hirelane.errors import Conflict, HirelaneError, InvalidValue
from hirelane.models import Candidate
from hirelane.services.base import Service
from hirelane.text import clean_name, is_email, normalize_tag, same_email

EDITABLE = (
    "name",
    "emails",
    "phone",
    "birth_date",
    "address",
    "salary_expectation",
    "source",
)


def check_salary(value) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise InvalidValue("A salary expectation is a whole number (a yearly amount).")
    return value


def check_emails(emails) -> list[str]:
    if isinstance(emails, str):
        emails = [emails]
    cleaned: list[str] = []
    for address in emails:
        address = address.strip()
        if not is_email(address):
            raise InvalidValue(f"{address!r} is not an email address.")
        if not any(same_email(address, known) for known in cleaned):
            cleaned.append(address)
    return cleaned


class CandidateService(Service):
    def create(
        self,
        name: str,
        emails=(),
        phone: str = "",
        birth_date: str | None = None,
        address: str = "",
        salary_expectation: int | None = None,
        source: str = "",
        tags=(),
    ) -> Candidate:
        row = {
            "id": ids.next_id(self.store, "candidates"),
            "name": self._name(name),
            "emails": check_emails(emails),
            "phone": phone.strip(),
            "birth_date": check_date(birth_date),
            "address": address.strip(),
            "salary_expectation": check_salary(salary_expectation),
            "source": source.strip().lower(),
            "tags": sorted({normalize_tag(tag) for tag in tags if tag.strip()}),
            "status": "active",
            "created_at": self.clock(),
        }
        self._check_unique(row["id"], row["emails"])
        self.store.put("candidates", row)
        self.publish("candidate.created", row["id"], row["id"])
        return Candidate.from_row(row)

    def get(self, candidate_id: str) -> Candidate:
        return Candidate.from_row(self.row("candidates", candidate_id, "candidate"))

    def active_row(self, candidate_id: str) -> dict:
        row = self.row("candidates", candidate_id, "candidate")
        if row["status"] == "forgotten":
            raise HirelaneError(f"Candidate {candidate_id} has been forgotten.")
        return row

    def all(self, include_forgotten: bool = False) -> list[Candidate]:
        return [
            Candidate.from_row(row)
            for row in self.store.rows("candidates")
            if include_forgotten or row["status"] != "forgotten"
        ]

    def update(self, candidate_id: str, **changes) -> Candidate:
        row = self.active_row(candidate_id)
        for key, value in changes.items():
            if key not in EDITABLE:
                raise InvalidValue(f"A candidate has no field {key!r} that can be changed.")
            row[key] = self._clean(key, value)
        self._check_unique(candidate_id, row["emails"])
        self.store.put("candidates", row)
        self.publish("candidate.updated", candidate_id, candidate_id, changed=sorted(changes))
        return Candidate.from_row(row)

    def find_by_email(self, address: str) -> list[Candidate]:
        return [
            Candidate.from_row(row)
            for row in self.store.rows("candidates")
            if row["status"] != "forgotten"
            and any(same_email(address, known) for known in row["emails"])
        ]

    def _check_unique(self, candidate_id: str, emails: list[str]) -> None:
        for address in emails:
            for other in self.find_by_email(address):
                if other.id != candidate_id:
                    raise Conflict(f"{address} already belongs to {other.name} ({other.id}).")

    def _clean(self, key: str, value):
        if key == "name":
            return self._name(value)
        if key == "emails":
            return check_emails(value)
        if key == "birth_date":
            return check_date(value)
        if key == "salary_expectation":
            return check_salary(value)
        if key == "source":
            return (value or "").strip().lower()
        return (value or "").strip()

    @staticmethod
    def _name(name: str) -> str:
        name = clean_name(name)
        if not name:
            raise InvalidValue("A candidate needs a name.")
        return name
