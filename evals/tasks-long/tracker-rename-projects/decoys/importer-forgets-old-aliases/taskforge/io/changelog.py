"""Release notes for a milestone, in Markdown: the issues done in it, grouped by type.

    # Website 1.0

    Workspace: Website (WEB)
    Due: 2026-04-01 (closed)

    ## Bugs
    - WEB-3 Login times out (sam)

    ## Stories
    - WEB-1 Sign up with a magic link

    Not done: 2 issues.
"""

from taskforge.text import plural

HEADINGS = (("story", "Stories"), ("task", "Tasks"), ("bug", "Bugs"))


def changelog(tracker, milestone_id: str) -> str:
    milestone = tracker.milestone(milestone_id)
    workspace = tracker.workspace(milestone.workspace)
    issues = tracker.milestone_issues(milestone.id)
    done = [issue for issue in issues if issue.status == "done"]
    lines = [f"# {workspace.name} {milestone.name}", "", f"Workspace: {workspace.name} ({workspace.key})"]
    if milestone.due:
        lines.append(f"Due: {milestone.due}" + (" (closed)" if milestone.closed else ""))
    for kind, heading in HEADINGS:
        group = [issue for issue in done if issue.type == kind]
        if not group:
            continue
        lines += ["", f"## {heading}"]
        for issue in group:
            who = f" ({issue.assignee})" if issue.assignee else ""
            lines.append(f"- {issue.id} {issue.title}{who}")
    if not done:
        lines += ["", "Nothing done yet."]
    left = len(issues) - len(done)
    if left:
        lines += ["", f"Not done: {plural(left, 'issue')}."]
    return "\n".join(lines) + "\n"
