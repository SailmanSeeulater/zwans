"""mailroom list ..., lists, segment ..."""

from mailroom.api.views import list_view, subscriber_view
from mailroom.cli.output import account_id, emit_json, list_line, plural, say, subscriber_line


def register(commands) -> None:
    lst = commands.add_parser("list", help="mailing lists")
    sub = lst.add_subparsers(dest="action", required=True)

    add = sub.add_parser("add")
    add.add_argument("name")
    add.add_argument("--double-opt-in", action="store_true")
    add.add_argument("--from-name", default="")
    add.add_argument("--from-email", default="")
    add.set_defaults(handler=add_list)

    show = sub.add_parser("show")
    show.add_argument("id")
    show.set_defaults(handler=show_list)

    copy = sub.add_parser("copy", help="copy active subscribers onto another list")
    copy.add_argument("source")
    copy.add_argument("target")
    copy.add_argument("--segment")
    copy.set_defaults(handler=copy_list)

    commands.add_parser("lists", help="every list of the account").set_defaults(handler=list_lists)

    segment = commands.add_parser("segment", help="segments of a list")
    gsub = segment.add_subparsers(dest="action", required=True)
    gadd = gsub.add_parser("add")
    gadd.add_argument("list")
    gadd.add_argument("name")
    gadd.add_argument("rules", nargs="+")
    gadd.add_argument("--any", action="store_true", help="match any rule instead of all")
    gadd.set_defaults(handler=add_segment)
    gshow = gsub.add_parser("show")
    gshow.add_argument("id")
    gshow.set_defaults(handler=show_segment)


def counts(room, list_id: str) -> dict[str, int]:
    found: dict[str, int] = {}
    for subscriber in room.subscribers_of(list_id):
        found[subscriber.status] = found.get(subscriber.status, 0) + 1
    return found


def add_list(room, args) -> bool:
    mailing_list = room.add_list(
        account_id(room, args),
        args.name,
        double_opt_in=args.double_opt_in,
        from_name=args.from_name,
        from_email=args.from_email,
    )
    say(f"Added list {mailing_list.id} {mailing_list.name}")
    return True


def list_lists(room, args) -> bool:
    lists = room.lists_of(account_id(room, args))
    if args.json:
        emit_json([list_view(lst, counts(room, lst.id)) for lst in lists])
        return False
    for mailing_list in lists:
        say(list_line(mailing_list, counts(room, mailing_list.id)))
    return False


def show_list(room, args) -> bool:
    mailing_list = room.mailing_list(args.id)
    found = counts(room, mailing_list.id)
    if args.json:
        emit_json(list_view(mailing_list, found))
        return False
    say(list_line(mailing_list, found))
    for responder in room.autoresponders.for_list(mailing_list.id):
        state = "" if responder.active else " (off)"
        say(
            f"  autoresponder {responder.id}: template {responder.template_id} "
            f"after {responder.delay_minutes} min{state}"
        )
    for segment in room.segments.for_list(mailing_list.id):
        say(f"  segment {segment.id} {segment.name}: {' & '.join(segment.rules)}")
    return False


def copy_list(room, args) -> bool:
    copied = room.copy_subscribers(args.source, args.target, args.segment)
    say(f"Copied {plural(len(copied), 'subscriber')} to {args.target}")
    return True


def add_segment(room, args) -> bool:
    segment = room.add_segment(args.list, args.name, args.rules, "any" if args.any else "all")
    say(f"Added segment {segment.id} {segment.name}")
    return True


def show_segment(room, args) -> bool:
    segment = room.segment(args.id)
    members = room.segment_members(segment.id)
    if args.json:
        emit_json({"segment": segment.to_row(), "members": [subscriber_view(m) for m in members]})
        return False
    joiner = " & " if segment.match == "all" else " | "
    say(f"{segment.name}  [{segment.id}]  {joiner.join(segment.rules)}")
    for member in members:
        say("  " + subscriber_line(member))
    return False
