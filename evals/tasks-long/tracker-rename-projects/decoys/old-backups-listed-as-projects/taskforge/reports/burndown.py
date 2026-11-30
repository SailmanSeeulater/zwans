"""Burndown of a milestone: story points still open at the end of each day, from the day
the milestone was created to its due date or today, whichever comes first (today when it
has no due date). Issues count from the first day, whenever they were added to the
milestone; an issue stops counting on the day it was resolved.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from taskforge.clock import day_of, parse_date
from taskforge.reports.tables import bar


@dataclass
class BurndownReport:
    milestone_id: str
    name: str
    workspace: str
    total: int
    days: list[tuple[date, int]]

    def to_dict(self) -> dict:
        return {
            "milestone": self.milestone_id,
            "name": self.name,
            "workspace": self.workspace,
            "total": self.total,
            "days": [{"date": day.isoformat(), "remaining": left} for day, left in self.days],
        }


def burndown_report(tracker, milestone_id: str, today: date | None = None) -> BurndownReport:
    milestone = tracker.milestone(milestone_id)
    issues = tracker.milestone_issues(milestone.id)
    today = today or day_of(tracker.clock())
    start = day_of(milestone.created_at)
    end = min(parse_date(milestone.due), today) if milestone.due else today
    total = sum(issue.estimate or 0 for issue in issues)
    days = []
    day = start
    while day <= end:
        left = sum(
            issue.estimate or 0
            for issue in issues
            if not (issue.resolved_at and day_of(issue.resolved_at) <= day)
        )
        days.append((day, left))
        day += timedelta(days=1)
    return BurndownReport(milestone.id, milestone.name, milestone.workspace, total, days)


def render_burndown(report: BurndownReport) -> str:
    lines = [f"Burndown for {report.name} (workspace {report.workspace}), {report.total} points"]
    for day, left in report.days:
        lines.append(f"  {day.isoformat()}  {left:>4}  {bar(left)}".rstrip())
    return "\n".join(lines) + "\n"
