"""Formatting for the command line, and a few argument helpers the command modules share."""

import json
import sys

from taskforge.errors import InvalidValue
from taskforge.models import Issue, Milestone, Project
from taskforge.text import join_names, plural


def say(*lines: str) -> None:
    for line in lines:
        print(line, file=sys.stdout)


def emit_json(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True))


def add_project_option(parser, help: str = "the project's key") -> None:
    parser.add_argument("--project", help=help)


def project_or_default(tracker, given: str | None) -> str:
    key = given or tracker.settings.default_project
    if not key:
        raise InvalidValue("No project given (use --project or set default_project).")
    return key


def split_labels(values: list[str]) -> list[str]:
    labels = []
    for value in values:
        labels += [part for part in value.replace(";", ",").split(",") if part.strip()]
    return labels


def project_line(project: Project, open_count: int) -> str:
    flag = "  (archived)" if project.archived else ""
    return f"{project.key:<10} {project.name:<24} {open_count} open{flag}"


def project_card(tracker, project: Project) -> list[str]:
    issues = tracker.list_issues(project=project.key)
    open_count = sum(1 for issue in issues if issue.open)
    lines = [f"Project {project.key}: {project.name}"]
    if project.archived:
        lines.append("Archived")
    lines.append(f"Lead: {project.lead or '-'}")
    if project.description:
        lines.append(f"Description: {project.description}")
    lines.append(f"Issues: {open_count} open, {len(issues)} in all")
    milestones = tracker.milestones(project=project.key)
    if milestones:
        lines.append("Milestones: " + ", ".join(milestone_label(m) for m in milestones))
    return lines


def milestone_label(milestone: Milestone) -> str:
    label = milestone.name
    if milestone.due:
        label += f" (due {milestone.due})"
    if milestone.closed:
        label += " [closed]"
    return label


def issue_line(issue: Issue) -> str:
    return (
        f"{issue.id:<8} {issue.status:<12} {issue.priority:<7} "
        f"{issue.assignee or '-':<8} {issue.title}"
    )


def issue_card(tracker, issue: Issue) -> list[str]:
    project = tracker.project(issue.project)
    lines = [
        f"{issue.id}  {issue.title}  [{issue.status}]",
        f"Project: {project.name} ({project.key})",
        f"Type: {issue.type}   Priority: {issue.priority}",
        f"Assignee: {issue.assignee or '-'}   Reporter: {issue.reporter or '-'}",
        f"Labels: {join_names(issue.labels)}",
    ]
    if issue.estimate is not None:
        lines.append(f"Estimate: {plural(issue.estimate, 'point')}")
    if issue.milestone_id:
        lines.append(f"Milestone: {tracker.milestone(issue.milestone_id).name}")
    lines.append(f"Watchers: {join_names(issue.watchers)}")
    lines.append(f"Created: {issue.created_at}   Updated: {issue.updated_at}")
    if issue.description:
        lines += ["", issue.description]
    comments = tracker.comments(issue.id)
    if comments:
        lines += ["", f"Comments ({len(comments)}):"]
        for comment in comments:
            lines.append(f"  {comment.author or 'someone'}, {comment.created_at}: {comment.body}")
    return lines


def issues_out(args, issues: list[Issue]) -> None:
    if args.json:
        emit_json([issue.to_dict() for issue in issues])
    elif issues:
        say(*(issue_line(issue) for issue in issues))
    else:
        say("No issues.")
