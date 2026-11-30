"""The notification emails: a subject and a body per event, filled in with str.format."""

TEMPLATES: dict[str, tuple[str, str]] = {
    "issue.created": (
        "[{workspace}] {issue} created: {title}",
        "A new {type} was filed in workspace {workspace_name}.\n"
        "\n"
        "{issue}: {title}\n"
        "Priority: {priority}\n"
        "Assignee: {assignee}\n"
        "Reporter: {reporter}\n"
        "\n"
        "{url}\n",
    ),
    "issue.assigned": (
        "[{workspace}] {issue} assigned to {assignee}",
        "{issue} ({title}) in workspace {workspace_name} is now assigned to {assignee}.\n"
        "\n"
        "{url}\n",
    ),
    "issue.transitioned": (
        "[{workspace}] {issue}: {before} -> {after}",
        "{issue} ({title}) moved from {before} to {after}.\n"
        "Workspace: {workspace_name}\n"
        "\n"
        "{url}\n",
    ),
    "comment.added": (
        "[{workspace}] New comment on {issue}",
        "{author} wrote on {issue} ({title}):\n"
        "\n"
        "{body}\n"
        "\n"
        "Workspace: {workspace_name}\n"
        "{url}\n",
    ),
    "milestone.closed": (
        "[{workspace}] Milestone {milestone} closed",
        "Milestone {milestone} of workspace {workspace_name} is closed: "
        "{done} of {total} issues done.\n",
    ),
}

DIGEST_SUBJECT = "Your open issues"
DIGEST_INTRO = "You have {issues} in {workspaces}:"
FOOTER = "\n-- \ntaskforge: you get this because you watch the issue or lead the workspace.\n"


def render(event: str, values: dict) -> tuple[str, str]:
    subject, body = TEMPLATES[event]
    return subject.format(**values), body.format(**values) + FOOTER
