"""taskforge workspace add/list/show/edit/archive/unarchive."""

from taskforge.cli.output import emit_json, workspace_card, workspace_line, say


def register(commands) -> None:
    workspace = commands.add_parser(
        "workspace", aliases=["project"], help="add, show, change and list workspaces"
    )
    sub = workspace.add_subparsers(dest="action", required=True)

    add = sub.add_parser("add")
    add.add_argument("key")
    add.add_argument("name")
    add.add_argument("--description", default="")
    add.add_argument("--lead", default="")
    add.set_defaults(handler=add_workspace)

    listing = sub.add_parser("list")
    listing.add_argument("--all", action="store_true", help="include archived workspaces")
    listing.set_defaults(handler=list_workspaces)

    show = sub.add_parser("show")
    show.add_argument("key")
    show.set_defaults(handler=show_workspace)

    edit = sub.add_parser("edit")
    edit.add_argument("key")
    edit.add_argument("--name")
    edit.add_argument("--description")
    edit.add_argument("--lead")
    edit.set_defaults(handler=edit_workspace)

    for name, handler in (("archive", archive_workspace), ("unarchive", unarchive_workspace)):
        parser = sub.add_parser(name)
        parser.add_argument("key")
        parser.set_defaults(handler=handler)


def add_workspace(tracker, args) -> bool:
    workspace = tracker.add_workspace(args.key, args.name, args.description, args.lead)
    say(f"Added workspace {workspace.key} {workspace.name}")
    return True


def open_counts(tracker) -> dict[str, int]:
    counts: dict[str, int] = {}
    for issue in tracker.list_issues(open_only=True):
        counts[issue.workspace] = counts.get(issue.workspace, 0) + 1
    return counts


def list_workspaces(tracker, args) -> bool:
    workspaces = tracker.workspaces(include_archived=args.all)
    counts = open_counts(tracker)
    if args.json:
        emit_json([{**p.to_dict(), "open_issues": counts.get(p.key, 0)} for p in workspaces])
    elif workspaces:
        say(*(workspace_line(p, counts.get(p.key, 0)) for p in workspaces))
    else:
        say("No workspaces.")
    return False


def show_workspace(tracker, args) -> bool:
    workspace = tracker.workspace(args.key)
    if args.json:
        counts = open_counts(tracker)
        emit_json({**workspace.to_dict(), "open_issues": counts.get(workspace.key, 0)})
    else:
        say(*workspace_card(tracker, workspace))
    return False


def edit_workspace(tracker, args) -> bool:
    before = tracker.workspace(args.key)
    changes = {"name": args.name, "description": args.description, "lead": args.lead}
    after = tracker.update_workspace(args.key, **changes)
    if after == before:
        say("Nothing to change.")
        return False
    say(f"Updated workspace {after.key}")
    return True


def archive_workspace(tracker, args) -> bool:
    workspace = tracker.archive_workspace(args.key)
    say(f"Archived workspace {workspace.key}")
    return True


def unarchive_workspace(tracker, args) -> bool:
    workspace = tracker.unarchive_workspace(args.key)
    say(f"Unarchived workspace {workspace.key}")
    return True
