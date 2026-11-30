"""fixit order ..."""

from fixit.cli.output import emit_json, order_card, order_json, order_line, say
from fixit.models import CATEGORIES, PRIORITIES, STATUSES


def register(commands) -> None:
    order = commands.add_parser("order", help="work orders")
    sub = order.add_subparsers(dest="action", required=True)

    add = sub.add_parser("add")
    add.add_argument("unit")
    add.add_argument("title")
    add.add_argument("--category", default="general", choices=CATEGORIES)
    add.add_argument("--priority", default="normal", choices=PRIORITIES)
    add.add_argument("--description", default="")
    add.add_argument("--resident")
    add.add_argument(
        "--assignee", action="append", help="a technician id or name (repeat for a crew)"
    )
    add.set_defaults(handler=add_order)

    listing = sub.add_parser("list")
    listing.add_argument("--status", choices=(*STATUSES, "open", "closed"))
    listing.add_argument("--building")
    listing.add_argument("--priority", choices=PRIORITIES)
    listing.add_argument("--assignee", help="a technician id, or 'none'")
    listing.set_defaults(handler=list_orders)

    find = sub.add_parser("find", help="orders matching a query (see fixit/query.py)")
    find.add_argument("query", nargs="+")
    find.set_defaults(handler=find_orders)

    show = sub.add_parser("show")
    show.add_argument("id")
    show.set_defaults(handler=show_order)

    update = sub.add_parser("update")
    update.add_argument("id")
    update.add_argument("--title")
    update.add_argument("--description")
    update.add_argument("--category", choices=CATEGORIES)
    update.add_argument("--priority", choices=PRIORITIES)
    update.set_defaults(handler=update_order)

    assign = sub.add_parser("assign")
    assign.add_argument("id")
    assign.add_argument("technician", nargs="+", help="technician ids or names, lead first")
    assign.set_defaults(handler=assign_order)

    unassign = sub.add_parser("unassign")
    unassign.add_argument("id")
    unassign.set_defaults(handler=unassign_order)

    for name, handler in (
        ("start", start_order),
        ("hold", hold_order),
        ("resume", resume_order),
        ("done", complete_order),
        ("cancel", cancel_order),
    ):
        command = sub.add_parser(name)
        command.add_argument("id")
        command.set_defaults(handler=handler)

    vendor = sub.add_parser("vendor", help="hand an order to an outside vendor")
    vendor.add_argument("id")
    vendor.add_argument("vendor")
    vendor.set_defaults(handler=send_to_vendor)

    note = sub.add_parser("note")
    note.add_argument("id")
    note.add_argument("text")
    note.add_argument("--author", default="")
    note.set_defaults(handler=add_note)

    log = sub.add_parser("log")
    log.add_argument("id")
    log.set_defaults(handler=show_log)


def _technician(fx, value: str | None) -> str | None:
    return fx.technicians.find(value).id if value else None


def add_order(fx, args) -> bool:
    order = fx.create_order(
        args.unit,
        args.title,
        category=args.category,
        priority=args.priority,
        description=args.description,
        resident_id=args.resident,
        assignees=[_technician(fx, value) for value in args.assignee or []],
    )
    say(f"Added {order.id} {order.title} (due {order.due_at})")
    return True


def _print_orders(fx, args, orders) -> None:
    if args.json:
        emit_json([order_json(order) for order in orders])
    else:
        say(*(order_line(order) for order in orders))


def list_orders(fx, args) -> bool:
    orders = fx.list_orders(
        status=args.status, building_id=args.building, priority=args.priority, assignee=args.assignee
    )
    _print_orders(fx, args, orders)
    return False


def find_orders(fx, args) -> bool:
    _print_orders(fx, args, fx.find_orders(" ".join(args.query)))
    return False


def show_order(fx, args) -> bool:
    order = fx.order(args.id)
    if args.json:
        emit_json(order_json(order))
    else:
        say(*order_card(fx, order))
    return False


def update_order(fx, args) -> bool:
    order = fx.update_order(
        args.id,
        title=args.title,
        description=args.description,
        category=args.category,
        priority=args.priority,
    )
    say(f"Updated {order.id} {order.title}")
    return True


def assign_order(fx, args) -> bool:
    order = fx.set_crew(args.id, [_technician(fx, value) for value in args.technician])
    say(f"{order.id} is assigned to {', '.join(order.assignees)}")
    return True


def unassign_order(fx, args) -> bool:
    order = fx.unassign(args.id)
    say(f"{order.id} has no one assigned")
    return True


def _status_change(method):
    def handler(fx, args) -> bool:
        order = method(fx, args.id)
        say(f"{order.id} is {order.status}")
        return True

    return handler


start_order = _status_change(lambda fx, oid: fx.start_order(oid))
hold_order = _status_change(lambda fx, oid: fx.hold_order(oid))
resume_order = _status_change(lambda fx, oid: fx.resume_order(oid))
complete_order = _status_change(lambda fx, oid: fx.complete_order(oid))
cancel_order = _status_change(lambda fx, oid: fx.cancel_order(oid))


def send_to_vendor(fx, args) -> bool:
    order = fx.send_to_vendor(args.id, args.vendor)
    say(f"{order.id} is with {fx.vendor(args.vendor).name}")
    return True


def add_note(fx, args) -> bool:
    fx.add_order_note(args.id, args.text, args.author)
    return True


def show_log(fx, args) -> bool:
    entries = fx.order_log(args.id)
    if args.json:
        emit_json([{"at": e.at, "kind": e.kind, "text": e.text} for e in entries])
    else:
        say(*(f"{e.at}  {e.kind:<10} {e.text}" for e in entries))
    return False
