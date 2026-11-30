"""Stale issues: open ones nobody has touched for a while."""

from taskforge.clock import days_between
from taskforge.models import Issue
from taskforge.text import plural
from taskforge.compat import renamed_keyword


@renamed_keyword()
def stale_issues(tracker, days: int | None = None, workspace: str | None = None) -> list[tuple[Issue, int]]:
    """Open issues not updated for `days` days or more (default: the stale_days setting),
    oldest first."""
    days = tracker.settings.stale_days if days is None else days
    now = tracker.clock()
    found = []
    for issue in tracker.list_issues(workspace=workspace, open_only=True):
        idle = days_between(issue.updated_at or issue.created_at, now)
        if idle >= days:
            found.append((issue, idle))
    found.sort(key=lambda item: (-item[1], item[0].workspace, item[0].number))
    return found


def render_stale(found: list[tuple[Issue, int]], days: int, workspace: str | None) -> str:
    scope = f"workspace {workspace}" if workspace else "all workspaces"
    if not found:
        return f"No stale issues in {scope}.\n"
    lines = [f"Stale issues in {scope} (no change for {plural(days, 'day')} or more):"]
    for issue, idle in found:
        lines.append(f"  {issue.id:<8} {plural(idle, 'day'):>9}  {issue.title}")
    return "\n".join(lines) + "\n"
