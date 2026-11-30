"""What webhook messages carry, per event.

    workspace.created / workspace.updated / workspace.archived
        {"workspace": {...workspace...}}            (+ "changed": [...] for workspace.updated)
    issue.created / issue.updated / issue.assigned
        {"issue": {...issue...}}                (+ "changed": [...] for issue.updated)
    issue.transitioned
        {"issue": {...}, "from": "todo", "to": "in_progress"}
    comment.added
        {"comment": {...}, "issue": {...}}
    milestone.created / milestone.closed
        {"milestone": {...}}
"""

from taskforge.models import Comment, Issue, Milestone, Workspace


def workspace_payload(workspace: Workspace) -> dict:
    return {"workspace": workspace.to_dict()}


def issue_body(issue: Issue) -> dict:
    data = issue.to_dict()
    del data["watchers"]
    return data


def issue_payload(issue: Issue) -> dict:
    return {"issue": issue_body(issue)}


def transition_payload(issue: Issue, before: str, after: str) -> dict:
    return {"issue": issue_body(issue), "from": before, "to": after}


def comment_payload(comment: Comment, issue: Issue) -> dict:
    return {"comment": comment.to_dict(), "issue": issue_body(issue)}


def milestone_payload(milestone: Milestone) -> dict:
    return {"milestone": milestone.to_dict()}


def with_changes(payload: dict, changed: list[str]) -> dict:
    return {**payload, "changed": sorted(changed)}
