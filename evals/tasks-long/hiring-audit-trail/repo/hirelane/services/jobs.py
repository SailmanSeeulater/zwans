"""Job openings: created open, closed when filled or by hand, reopened by hand."""

from hirelane import ids
from hirelane.errors import HirelaneError, InvalidValue
from hirelane.models import Job
from hirelane.services.base import Service
from hirelane.text import clean_name

EDITABLE = ("title", "department", "location", "openings", "hiring_manager")


class JobService(Service):
    def create(
        self,
        title: str,
        department: str = "",
        location: str = "",
        openings: int = 1,
        hiring_manager: str = "",
    ) -> Job:
        row = {
            "id": ids.next_id(self.store, "jobs"),
            "title": self._title(title),
            "department": department.strip(),
            "location": location.strip(),
            "openings": self._openings(openings),
            "hiring_manager": hiring_manager.strip(),
            "status": "open",
            "opened_at": self.clock(),
            "closed_at": None,
        }
        self.store.put("jobs", row)
        self.publish("job.created", row["id"])
        return Job.from_row(row)

    def get(self, job_id: str) -> Job:
        return Job.from_row(self.row("jobs", job_id, "job"))

    def all(self, status: str | None = None) -> list[Job]:
        rows = self.store.rows("jobs")
        return [Job.from_row(row) for row in rows if status is None or row["status"] == status]

    def update(self, job_id: str, **changes) -> Job:
        row = self.row("jobs", job_id, "job")
        for key, value in changes.items():
            if key not in EDITABLE:
                raise InvalidValue(f"A job has no field {key!r} that can be changed.")
            if key == "title":
                value = self._title(value)
            elif key == "openings":
                value = self._openings(value)
            else:
                value = str(value).strip()
            row[key] = value
        self.store.put("jobs", row)
        self.publish("job.updated", job_id)
        return Job.from_row(row)

    def close(self, job_id: str) -> Job:
        row = self.row("jobs", job_id, "job")
        if row["status"] == "closed":
            raise HirelaneError(f"Job {job_id} is already closed.")
        row["status"] = "closed"
        row["closed_at"] = self.clock()
        self.store.put("jobs", row)
        self.publish("job.closed", job_id)
        return Job.from_row(row)

    def reopen(self, job_id: str) -> Job:
        row = self.row("jobs", job_id, "job")
        if row["status"] == "open":
            raise HirelaneError(f"Job {job_id} is already open.")
        row["status"] = "open"
        row["closed_at"] = None
        self.store.put("jobs", row)
        self.publish("job.updated", job_id)
        return Job.from_row(row)

    def hires(self, job_id: str) -> int:
        return len(self.store.find("applications", job_id=job_id, stage="hired"))

    def close_if_filled(self, job_id: str) -> bool:
        row = self.row("jobs", job_id, "job")
        if row["status"] == "open" and self.hires(job_id) >= row["openings"]:
            self.close(job_id)
            return True
        return False

    @staticmethod
    def _title(title: str) -> str:
        title = clean_name(title)
        if not title:
            raise InvalidValue("A job needs a title.")
        return title

    @staticmethod
    def _openings(openings) -> int:
        if isinstance(openings, bool) or not isinstance(openings, int) or openings < 1:
            raise InvalidValue("Openings must be a whole number of at least 1.")
        return openings
