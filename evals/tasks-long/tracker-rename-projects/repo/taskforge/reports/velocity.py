"""Velocity: story points of issues done per week, for the last few weeks.

An issue counts in the week of its `resolved_at` if its status is `done` (closed issues
weren't done, so they don't count). Weeks are ISO weeks, Monday to Sunday, in UTC.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from taskforge.clock import day_of, week_starts
from taskforge.text import plural


@dataclass
class WeekRow:
    start: date
    points: int = 0
    issues: int = 0

    @property
    def week(self) -> str:
        year, week, _ = self.start.isocalendar()
        return f"{year}-W{week:02d}"

    def to_dict(self) -> dict:
        return {
            "week": self.week,
            "start": self.start.isoformat(),
            "points": self.points,
            "issues": self.issues,
        }


@dataclass
class VelocityReport:
    project: str | None
    weeks: list[WeekRow]

    @property
    def average(self) -> float:
        return round(sum(w.points for w in self.weeks) / len(self.weeks), 1) if self.weeks else 0.0

    def to_dict(self) -> dict:
        return {
            "project": self.project,
            "weeks": [week.to_dict() for week in self.weeks],
            "average_points": self.average,
        }


def velocity_report(
    tracker, project: str | None = None, weeks: int = 4, today: date | None = None
) -> VelocityReport:
    key = tracker.project(project).key if project is not None else None
    today = today or day_of(tracker.clock())
    rows = [WeekRow(start) for start in week_starts(today, weeks)]
    for issue in tracker.list_issues(project=key, status="done"):
        if not issue.resolved_at:
            continue
        resolved = day_of(issue.resolved_at)
        for row in rows:
            if row.start <= resolved < row.start + timedelta(days=7):
                row.points += issue.estimate or 0
                row.issues += 1
    return VelocityReport(key, rows)


def render_velocity(report: VelocityReport) -> str:
    scope = f"project {report.project}" if report.project else "all projects"
    lines = [f"Velocity for {scope} (last {plural(len(report.weeks), 'week')})"]
    for row in report.weeks:
        lines.append(
            f"  {row.week}  {plural(row.points, 'point'):>10}  {plural(row.issues, 'issue')}"
        )
    lines.append(f"Average: {report.average} points a week")
    return "\n".join(lines) + "\n"
