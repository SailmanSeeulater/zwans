"""The daily digest: one mail per person with open issues assigned to them.

    Subject: Your open issues

    You have 3 open issues in 2 workspaces:

      API-2   [todo]         Rate limits
      WEB-1   [in_progress]  Sign up with a magic link
      WEB-4   [review]       Login times out

Issues in archived workspaces are left out.
"""

from collections import defaultdict

from taskforge.notify.templates import DIGEST_INTRO, DIGEST_SUBJECT, FOOTER
from taskforge.text import plural


def digest_bodies(tracker) -> dict[str, str]:
    archived = {p.key for p in tracker.workspaces(include_archived=True) if p.archived}
    mine = defaultdict(list)
    for issue in tracker.list_issues(open_only=True):
        if issue.assignee and issue.workspace not in archived:
            mine[issue.assignee].append(issue)
    bodies = {}
    for person, issues in sorted(mine.items()):
        workspaces = {issue.workspace for issue in issues}
        intro = DIGEST_INTRO.format(
            issues=plural(len(issues), "open issue"), workspaces=plural(len(workspaces), "workspace")
        )
        lines = [intro, ""]
        for issue in issues:
            lines.append(f"  {issue.id:<7} {'[' + issue.status + ']':<14} {issue.title}")
        bodies[person] = "\n".join(lines) + "\n" + FOOTER
    return bodies


def send_digests(tracker) -> int:
    bodies = digest_bodies(tracker)
    with tracker.operation("digest"):
        for person, body in bodies.items():
            tracker.mailer.queue(person, DIGEST_SUBJECT, body)
    return len(bodies)
