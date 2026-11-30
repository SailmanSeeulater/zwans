"""Aging: how long open issues have been open, in buckets, and the oldest ones."""

from dataclasses import dataclass
from datetime import date

from taskforge.clock import day_of
from taskforge.text import plural
from taskforge.compat import renamed_keyword

BUCKETS = (("0-7", 0, 7), ("8-30", 8, 30), ("31-90", 31, 90), ("90+", 91, None))


@dataclass
class AgingReport:
    workspace: str | None
    buckets: dict[str, int]
    oldest: list[tuple[str, int, str]]  # id, days open, title

    def to_dict(self) -> dict:
        return {
            "workspace": self.workspace,
            "buckets": dict(self.buckets),
            "oldest": [{"id": i, "days": d, "title": t} for i, d, t in self.oldest],
        }


def bucket_of(days: int) -> str:
    for name, low, high in BUCKETS:
        if days >= low and (high is None or days <= high):
            return name
    return BUCKETS[0][0]


@renamed_keyword()
def aging_report(
    tracker, workspace: str | None = None, today: date | None = None, top: int = 5
) -> AgingReport:
    key = tracker.workspace(workspace).key if workspace is not None else None
    today = today or day_of(tracker.clock())
    buckets = {name: 0 for name, _, _ in BUCKETS}
    ages = []
    for issue in tracker.list_issues(workspace=key, open_only=True):
        days = (today - day_of(issue.created_at)).days
        buckets[bucket_of(days)] += 1
        ages.append((issue.id, days, issue.title))
    ages.sort(key=lambda item: (-item[1], item[0]))
    return AgingReport(key, buckets, ages[:top])


def render_aging(report: AgingReport) -> str:
    scope = f"workspace {report.workspace}" if report.workspace else "all workspaces"
    lines = [f"Open issues by age ({scope})"]
    for name, count in report.buckets.items():
        lines.append(f"  {name:>6} days  {count}")
    if report.oldest:
        lines.append("Oldest:")
        for issue_id, days, title in report.oldest:
            lines.append(f"  {issue_id:<10} {plural(days, 'day'):>9}  {title}")
    return "\n".join(lines) + "\n"
