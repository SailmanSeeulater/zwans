"""taskforge project add/list/show/edit/archive/unarchive."""

from taskforge.cli.output import emit_json, project_card, project_line, say


def register(commands) -> None:
    project = commands.add_parser("project", help="add, show, change and list projects")
    sub = project.add_subparsers(dest="action", required=True)

    add = sub.add_parser("add")
    add.add_argument("key")
    add.add_argument("name")
    add.add_argument("--description", default="")
    add.add_argument("--lead", default="")
    add.set_defaults(handler=add_project)

    listing = sub.add_parser("list")
    listing.add_argument("--all", action="store_true", help="include archived projects")
    listing.set_defaults(handler=list_projects)

    show = sub.add_parser("show")
    show.add_argument("key")
    show.set_defaults(handler=show_project)

    edit = sub.add_parser("edit")
    edit.add_argument("key")
    edit.add_argument("--name")
    edit.add_argument("--description")
    edit.add_argument("--lead")
    edit.set_defaults(handler=edit_project)

    for name, handler in (("archive", archive_project), ("unarchive", unarchive_project)):
        parser = sub.add_parser(name)
        parser.add_argument("key")
        parser.set_defaults(handler=handler)


def add_project(tracker, args) -> bool:
    project = tracker.add_project(args.key, args.name, args.description, args.lead)
    say(f"Added project {project.key} {project.name}")
    return True


def open_counts(tracker) -> dict[str, int]:
    counts: dict[str, int] = {}
    for issue in tracker.list_issues(open_only=True):
        counts[issue.project] = counts.get(issue.project, 0) + 1
    return counts


def list_projects(tracker, args) -> bool:
    projects = tracker.projects(include_archived=args.all)
    counts = open_counts(tracker)
    if args.json:
        emit_json([{**p.to_dict(), "open_issues": counts.get(p.key, 0)} for p in projects])
    elif projects:
        say(*(project_line(p, counts.get(p.key, 0)) for p in projects))
    else:
        say("No projects.")
    return False


def show_project(tracker, args) -> bool:
    project = tracker.project(args.key)
    if args.json:
        counts = open_counts(tracker)
        emit_json({**project.to_dict(), "open_issues": counts.get(project.key, 0)})
    else:
        say(*project_card(tracker, project))
    return False


def edit_project(tracker, args) -> bool:
    before = tracker.project(args.key)
    changes = {"name": args.name, "description": args.description, "lead": args.lead}
    after = tracker.update_project(args.key, **changes)
    if after == before:
        say("Nothing to change.")
        return False
    say(f"Updated project {after.key}")
    return True


def archive_project(tracker, args) -> bool:
    project = tracker.archive_project(args.key)
    say(f"Archived project {project.key}")
    return True


def unarchive_project(tracker, args) -> bool:
    project = tracker.unarchive_project(args.key)
    say(f"Unarchived project {project.key}")
    return True
