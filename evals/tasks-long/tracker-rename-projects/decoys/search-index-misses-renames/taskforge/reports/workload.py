"""Workload: open issues and points per assignee, and how they spread over workspaces."""

from collections import Counter
from dataclasses import dataclass, field

from taskforge.reports.tables import table


@dataclass
class Load:
    open: int = 0
    points: int = 0
    by_workspace: Counter = field(default_factory=Counter)

    def to_dict(self) -> dict:
        return {"open": self.open, "points": self.points, "by_workspace": dict(sorted(self.by_workspace.items()))}


@dataclass
class WorkloadReport:
    assignees: dict[str, Load]
    unassigned: int

    def to_dict(self) -> dict:
        return {
            "assignees": {name: load.to_dict() for name, load in sorted(self.assignees.items())},
            "unassigned": self.unassigned,
        }


def workload_report(tracker) -> WorkloadReport:
    loads: dict[str, Load] = {}
    unassigned = 0
    archived = {p.key for p in tracker.workspaces(include_archived=True) if p.archived}
    for issue in tracker.list_issues(open_only=True):
        if issue.workspace in archived:
            continue
        if not issue.assignee:
            unassigned += 1
            continue
        load = loads.setdefault(issue.assignee, Load())
        load.open += 1
        load.points += issue.estimate or 0
        load.by_workspace[issue.workspace] += 1
    return WorkloadReport(loads, unassigned)


def render_workload(report: WorkloadReport) -> str:
    rows = []
    for name, load in sorted(report.assignees.items()):
        spread = ", ".join(f"{key} {n}" for key, n in sorted(load.by_workspace.items()))
        rows.append([name, load.open, load.points, spread])
    lines = table(["Assignee", "Open", "Points", "Workspaces"], rows) if rows else ["Nobody has open issues."]
    lines.append(f"Unassigned: {report.unassigned}")
    return "\n".join(lines) + "\n"
