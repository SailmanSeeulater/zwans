"""taskforge issue ..., comment, comments, find, labels."""

from taskforge.cli.output import (
    add_workspace_option,
    emit_json,
    issue_card,
    issues_out,
    workspace_or_default,
    say,
    split_labels,
)
from taskforge.text import join_names


def register(commands) -> None:
    issue = commands.add_parser("issue", help="file, show, change and list issues")
    sub = issue.add_subparsers(dest="action", required=True)

    add = sub.add_parser("add")
    add.add_argument("title")
    add_workspace_option(add, "the workspace to file it in (default: default_workspace)")
    add.add_argument("--type", default="task")
    add.add_argument("--priority", default="medium")
    add.add_argument("--assignee", default="")
    add.add_argument("--reporter", default="")
    add.add_argument("--label", action="append", default=[])
    add.add_argument("--estimate")
    add.add_argument("--milestone", help="a milestone of the workspace, by name or id")
    add.add_argument("--description", default="")
    add.set_defaults(handler=add_issue)

    show = sub.add_parser("show")
    show.add_argument("id")
    show.set_defaults(handler=show_issue)

    listing = sub.add_parser("list")
    add_workspace_option(listing)
    listing.add_argument("--status")
    listing.add_argument("--assignee")
    listing.add_argument("--open", action="store_true", help="only open issues")
    listing.set_defaults(handler=list_issues)

    edit = sub.add_parser("edit")
    edit.add_argument("id")
    edit.add_argument("--title")
    edit.add_argument("--type")
    edit.add_argument("--priority")
    edit.add_argument("--estimate")
    edit.add_argument("--description")
    edit.add_argument("--reporter")
    edit.add_argument("--milestone")
    edit.set_defaults(handler=edit_issue)

    assign = sub.add_parser("assign")
    assign.add_argument("id")
    assign.add_argument("assignee", nargs="?", default="")
    assign.set_defaults(handler=assign_issue)

    status = sub.add_parser("status", help="move an issue to another status")
    status.add_argument("id")
    status.add_argument("status")
    status.set_defaults(handler=move_issue)

    for name, handler in (("label", label_issue), ("unlabel", unlabel_issue)):
        parser = sub.add_parser(name)
        parser.add_argument("id")
        parser.add_argument("labels", nargs="+")
        parser.set_defaults(handler=handler)

    for name, handler in (("watch", watch_issue), ("unwatch", unwatch_issue)):
        parser = sub.add_parser(name)
        parser.add_argument("id")
        parser.add_argument("person")
        parser.set_defaults(handler=handler)

    comment = commands.add_parser("comment", help="comment on an issue")
    comment.add_argument("id")
    comment.add_argument("text")
    comment.add_argument("--author", default="")
    comment.set_defaults(handler=add_comment)

    comments = commands.add_parser("comments", help="an issue's comments")
    comments.add_argument("id")
    comments.set_defaults(handler=list_comments)

    find = commands.add_parser("find", help="find issues with a query")
    find.add_argument("query", nargs="+")
    find.set_defaults(handler=find_issues)

    commands.add_parser("labels", help="labels and how many issues have each").set_defaults(
        handler=list_labels
    )


def milestone_id(tracker, workspace: str, given: str | None) -> str | None:
    if not given:
        return None
    return tracker.milestones_service.find(workspace, given).id


def add_issue(tracker, args) -> bool:
    workspace = workspace_or_default(tracker, args.workspace)
    issue = tracker.add_issue(
        workspace,
        args.title,
        type=args.type,
        priority=args.priority,
        assignee=args.assignee,
        reporter=args.reporter,
        labels=split_labels(args.label),
        estimate=args.estimate,
        milestone_id=milestone_id(tracker, workspace, args.milestone),
        description=args.description,
    )
    say(f"Filed {issue.id} {issue.title}")
    return True


def show_issue(tracker, args) -> bool:
    issue = tracker.issue(args.id)
    if args.json:
        data = issue.to_dict()
        data["comments"] = [c.to_dict() for c in tracker.comments(issue.id)]
        emit_json(data)
    else:
        say(*issue_card(tracker, issue))
    return False


def list_issues(tracker, args) -> bool:
    issues = tracker.list_issues(
        workspace=args.workspace, status=args.status, assignee=args.assignee, open_only=args.open
    )
    issues_out(args, issues)
    return False


def edit_issue(tracker, args) -> bool:
    before = tracker.issue(args.id)
    changes = {
        name: value
        for name, value in (
            ("title", args.title),
            ("type", args.type),
            ("priority", args.priority),
            ("estimate", args.estimate),
            ("description", args.description),
            ("reporter", args.reporter),
        )
        if value is not None
    }
    if args.milestone is not None:
        changes["milestone_id"] = milestone_id(tracker, before.workspace, args.milestone)
    after = tracker.update_issue(args.id, **changes)
    if after == before:
        say("Nothing to change.")
        return False
    say(f"Updated {after.id}")
    return True


def assign_issue(tracker, args) -> bool:
    issue = tracker.assign(args.id, args.assignee)
    say(f"Assigned {issue.id} to {issue.assignee}" if issue.assignee else f"Unassigned {issue.id}")
    return True


def move_issue(tracker, args) -> bool:
    before = tracker.issue(args.id)
    after = tracker.transition(args.id, args.status)
    say(f"{after.id}: {before.status} -> {after.status}")
    return True


def label_issue(tracker, args) -> bool:
    issue = tracker.label(args.id, *split_labels(args.labels))
    say(f"{issue.id} labels: {join_names(issue.labels)}")
    return True


def unlabel_issue(tracker, args) -> bool:
    issue = tracker.unlabel(args.id, *split_labels(args.labels))
    say(f"{issue.id} labels: {join_names(issue.labels)}")
    return True


def watch_issue(tracker, args) -> bool:
    issue = tracker.watch(args.id, args.person)
    say(f"{issue.id} watchers: {join_names(issue.watchers)}")
    return True


def unwatch_issue(tracker, args) -> bool:
    issue = tracker.unwatch(args.id, args.person)
    say(f"{issue.id} watchers: {join_names(issue.watchers)}")
    return True


def add_comment(tracker, args) -> bool:
    comment = tracker.comment(args.id, args.text, args.author)
    say(f"Added {comment.id} to {comment.issue_id}")
    return True


def list_comments(tracker, args) -> bool:
    comments = tracker.comments(args.id)
    if args.json:
        emit_json([c.to_dict() for c in comments])
    elif comments:
        for c in comments:
            say(f"{c.id:<6} {c.author or '-':<8} {c.created_at}  {c.body}")
    else:
        say("No comments.")
    return False


def find_issues(tracker, args) -> bool:
    issues_out(args, tracker.find(" ".join(args.query)))
    return False


def list_labels(tracker, args) -> bool:
    counts = tracker.label_counts()
    if args.json:
        emit_json(counts)
    elif counts:
        say(*(f"{label:<20} {n}" for label, n in counts.items()))
    else:
        say("No labels.")
    return False
