"""taskforge filter save/list/run/delete."""

from taskforge.cli.output import emit_json, issues_out, say


def register(commands) -> None:
    saved = commands.add_parser("filter", help="saved queries")
    sub = saved.add_subparsers(dest="action", required=True)

    save = sub.add_parser("save")
    save.add_argument("name")
    save.add_argument("query", nargs="+")
    save.add_argument("--owner", default="")
    save.set_defaults(handler=save_filter)

    listing = sub.add_parser("list")
    listing.add_argument("--owner")
    listing.set_defaults(handler=list_filters)

    run = sub.add_parser("run")
    run.add_argument("name")
    run.set_defaults(handler=run_filter)

    delete = sub.add_parser("delete")
    delete.add_argument("name")
    delete.set_defaults(handler=delete_filter)


def save_filter(tracker, args) -> bool:
    saved = tracker.save_filter(args.name, " ".join(args.query), args.owner)
    say(f"Saved filter {saved.id} {saved.name}: {saved.query}")
    return True


def list_filters(tracker, args) -> bool:
    saved = tracker.saved_filters(args.owner)
    if args.json:
        emit_json([f.to_dict() for f in saved])
    elif saved:
        say(*(f"{f.id:<5} {f.name:<20} {f.query}" for f in saved))
    else:
        say("No saved filters.")
    return False


def run_filter(tracker, args) -> bool:
    issues_out(args, tracker.run_filter(args.name))
    return False


def delete_filter(tracker, args) -> bool:
    saved = tracker.saved_filter(args.name)
    tracker.delete_filter(saved.id)
    say(f"Deleted filter {saved.name}")
    return True
