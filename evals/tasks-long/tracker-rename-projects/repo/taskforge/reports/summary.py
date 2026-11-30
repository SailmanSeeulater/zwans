"""The summary report: issues per project and status, open story points.

It reads the tables straight from the store (one pass, no model objects), because it is
run over large files by cron and has to be quick.
"""

from dataclasses import dataclass, field

from taskforge.reports.tables import table
from taskforge.workflow import RESOLVED, STATUSES


@dataclass
class SummaryRow:
    project: str
    name: str
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(STATUSES, 0))
    open_points: int = 0

    @property
    def open(self) -> int:
        return sum(n for status, n in self.counts.items() if status not in RESOLVED)

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def to_dict(self) -> dict:
        return {
            "project": self.project,
            "name": self.name,
            "counts": dict(self.counts),
            "open": self.open,
            "total": self.total,
            "open_points": self.open_points,
        }


@dataclass
class SummaryReport:
    rows: list[SummaryRow]

    def to_dict(self) -> dict:
        return {
            "rows": [row.to_dict() for row in self.rows],
            "total": {
                "open": sum(row.open for row in self.rows),
                "total": sum(row.total for row in self.rows),
                "open_points": sum(row.open_points for row in self.rows),
            },
        }


def summary_report(tracker, project: str | None = None, include_archived: bool = False):
    store = tracker.store
    wanted = tracker.project(project).key if project is not None else None
    rows: dict[str, SummaryRow] = {}
    for row in store.rows("projects"):
        if wanted is not None and row["id"] != wanted:
            continue
        if row["archived"] and not include_archived and wanted is None:
            continue
        rows[row["id"]] = SummaryRow(row["id"], row["name"])
    for issue in store.rows("issues"):
        summary = rows.get(issue["project"])
        if summary is None:
            continue
        summary.counts[issue["status"]] += 1
        if issue["status"] not in RESOLVED:
            summary.open_points += issue.get("estimate") or 0
    return SummaryReport(list(rows.values()))


def render_summary(report: SummaryReport) -> str:
    headers = ["Project", "Name", *STATUSES, "Open", "Total", "Points"]
    body = [
        [row.project, row.name, *row.counts.values(), row.open, row.total, row.open_points]
        for row in report.rows
    ]
    totals = report.to_dict()["total"]
    footer = ["Total", "", *[""] * len(STATUSES), totals["open"], totals["total"], totals["open_points"]]
    if not body:
        return "No projects.\n"
    return "\n".join(table(headers, body, footer)) + "\n"
