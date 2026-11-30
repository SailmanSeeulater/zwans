"""taskforge milestone add/list/show/close."""

from taskforge.cli.output import (
    add_workspace_option,
    emit_json,
    issue_line,
    milestone_label,
    workspace_or_default,
    say,
)


def register(commands) -> None:
    milestone = commands.add_parser("milestone", help="milestones of a workspace")
    sub = milestone.add_subparsers(dest="action", required=True)

    add = sub.add_parser("add")
    add.add_argument("name")
    add_workspace_option(add, "the workspace it belongs to (default: default_workspace)")
    add.add_argument("--due", help="YYYY-MM-DD")
    add.set_defaults(handler=add_milestone)

    listing = sub.add_parser("list")
    add_workspace_option(listing)
    listing.add_argument("--open", action="store_true", help="leave out closed milestones")
    listing.set_defaults(handler=list_milestones)

    show = sub.add_parser("show")
    show.add_argument("id")
    show.set_defaults(handler=show_milestone)

    close = sub.add_parser("close")
    close.add_argument("id")
    close.set_defaults(handler=close_milestone)


def progress(tracker, milestone_id: str) -> tuple[int, int]:
    issues = tracker.milestone_issues(milestone_id)
    return sum(1 for issue in issues if issue.status == "done"), len(issues)


def add_milestone(tracker, args) -> bool:
    workspace = workspace_or_default(tracker, args.workspace)
    milestone = tracker.add_milestone(workspace, args.name, args.due)
    say(f"Added milestone {milestone.id} {milestone.name} to workspace {milestone.workspace}")
    return True


def list_milestones(tracker, args) -> bool:
    milestones = tracker.milestones(workspace=args.workspace, include_closed=not args.open)
    if args.json:
        emit_json([m.to_dict() for m in milestones])
    elif milestones:
        for m in milestones:
            done, total = progress(tracker, m.id)
            say(f"{m.id:<5} {m.workspace:<10} {milestone_label(m)}  {done}/{total} done")
    else:
        say("No milestones.")
    return False


def show_milestone(tracker, args) -> bool:
    milestone = tracker.milestone(args.id)
    issues = tracker.milestone_issues(milestone.id)
    if args.json:
        emit_json({**milestone.to_dict(), "issues": [issue.id for issue in issues]})
        return False
    done, total = progress(tracker, milestone.id)
    workspace = tracker.workspace(milestone.workspace)
    say(
        f"Milestone {milestone.id}: {milestone_label(milestone)}",
        f"Workspace: {workspace.name} ({workspace.key})",
        f"Done: {done} of {total}",
    )
    if issues:
        say("", *(issue_line(issue) for issue in issues))
    return False


def close_milestone(tracker, args) -> bool:
    milestone = tracker.close_milestone(args.id)
    say(f"Closed milestone {milestone.id} {milestone.name}")
    return True
