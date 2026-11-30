"""The summary report: issues per workspace and status, open story points.

It reads the tables straight from the store (one pass, no model objects), because it is
run over large files by cron and has to be quick.
"""

from dataclasses import dataclass, field

from taskforge.reports.tables import table
from taskforge.workflow import RESOLVED, STATUSES
from taskforge.compat import renamed_keyword


@dataclass
class SummaryRow:
    workspace: str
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
            "workspace": self.workspace,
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


@renamed_keyword()
def summary_report(tracker, workspace: str | None = None, include_archived: bool = False):
    store = tracker.store
    wanted = tracker.workspace(workspace).key if workspace is not None else None
    rows: dict[str, SummaryRow] = {}
    for row in store.rows("workspaces"):
        if wanted is not None and row["id"] != wanted:
            continue
        if row["archived"] and not include_archived and wanted is None:
            continue
        rows[row["id"]] = SummaryRow(row["id"], row["name"])
    for issue in store.rows("issues"):
        summary = rows.get(issue["workspace"])
        if summary is None:
            continue
        summary.counts[issue["status"]] += 1
        if issue["status"] not in RESOLVED:
            summary.open_points += issue.get("estimate") or 0
    return SummaryReport(list(rows.values()))


def render_summary(report: SummaryReport) -> str:
    headers = ["Workspace", "Name", *STATUSES, "Open", "Total", "Points"]
    body = [
        [row.workspace, row.name, *row.counts.values(), row.open, row.total, row.open_points]
        for row in report.rows
    ]
    totals = report.to_dict()["total"]
    footer = ["Total", "", *[""] * len(STATUSES), totals["open"], totals["total"], totals["open_points"]]
    if not body:
        return "No workspaces.\n"
    return "\n".join(table(headers, body, footer)) + "\n"
