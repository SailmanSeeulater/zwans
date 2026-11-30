"""`shelfwise hold ...`."""

from shelfwise.cli.output import emit_json, say


def register(commands) -> None:
    hold = commands.add_parser("hold", help="holds")
    sub = hold.add_subparsers(dest="action", required=True)
    place = sub.add_parser("place", help="place a hold on a title")
    place.add_argument("title_id")
    place.add_argument("member")
    place.add_argument("--pickup", required=True, help="the branch to pick it up at")
    place.set_defaults(handler=place_hold)
    cancel = sub.add_parser("cancel", help="cancel a hold")
    cancel.add_argument("hold_id")
    cancel.set_defaults(handler=cancel_hold)
    queue = sub.add_parser("queue", help="who is waiting for a title")
    queue.add_argument("title_id")
    queue.set_defaults(handler=show_queue)


def place_hold(library, args) -> bool:
    hold = library.place_hold(args.title_id, args.member, args.pickup)
    if args.json:
        emit_json({**hold.to_row(), "ahead": library.holds.ahead_of(hold)})
        return True
    title = library.title(hold.title_id)
    member = library.member(hold.member_id)
    branch = library.branch(hold.pickup_branch)
    t = args.t
    lines = [t("hold.placed", id=hold.id, title=title.title, member=member.name)]
    if hold.status == "ready":
        lines.append(t("hold.ready_now", branch=branch.name))
    elif hold.status == "in_transit":
        lines.append(t("hold.on_its_way", branch=branch.name))
    else:
        lines.append(t("hold.ahead", count=library.holds.ahead_of(hold)))
    say(*lines)
    return True


def cancel_hold(library, args) -> bool:
    hold = library.cancel_hold(args.hold_id)
    if args.json:
        emit_json(hold.to_row())
    else:
        say(args.t("hold.cancelled", id=hold.id))
    return True


def show_queue(library, args) -> bool:
    title = library.title(args.title_id)
    queue = library.queue(title.id)
    if args.json:
        emit_json([hold.to_row() for hold in queue])
        return False
    if not queue:
        say(args.t("hold.queue_none", title=title.title))
    for position, hold in enumerate(queue, start=1):
        member = library.member(hold.member_id)
        say(
            args.t("hold.queue_line", position=position, member=member.name, date=hold.placed_on)
        )
    return False
