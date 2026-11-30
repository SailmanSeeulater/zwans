"""fixit tech ..."""

from fixit.cli.output import emit_json, order_json, order_line, say, technician_card, technician_line
from fixit.models import CATEGORIES
from fixit.payloads import technician_payload


def register(commands) -> None:
    tech = commands.add_parser("tech", help="technicians")
    sub = tech.add_subparsers(dest="action", required=True)

    add = sub.add_parser("add")
    add.add_argument("name")
    add.add_argument("--email", default="")
    add.add_argument("--phone", default="")
    add.add_argument("--skill", action="append", default=[], choices=CATEGORIES)
    add.add_argument("--hours", help='like "mon-fri 08:00-16:00, sat 09:00-12:00"')
    add.set_defaults(handler=add_technician)

    listing = sub.add_parser("list")
    listing.add_argument("--all", action="store_true", help="include inactive technicians")
    listing.set_defaults(handler=list_technicians)

    show = sub.add_parser("show")
    show.add_argument("id")
    show.set_defaults(handler=show_technician)

    update = sub.add_parser("update")
    update.add_argument("id")
    update.add_argument("--name")
    update.add_argument("--email")
    update.add_argument("--phone")
    update.add_argument("--skill", action="append", choices=CATEGORIES)
    update.add_argument("--hours")
    update.set_defaults(handler=update_technician)

    deactivate = sub.add_parser("deactivate")
    deactivate.add_argument("id")
    deactivate.set_defaults(handler=deactivate_technician)

    orders = sub.add_parser("orders", help="a technician's open orders")
    orders.add_argument("id")
    orders.set_defaults(handler=technician_orders)


def add_technician(fx, args) -> bool:
    technician = fx.add_technician(args.name, args.email, args.phone, args.skill, args.hours)
    say(f"Added {technician.id} {technician.name}")
    return True


def list_technicians(fx, args) -> bool:
    technicians = fx.list_technicians(include_inactive=args.all)
    if args.json:
        emit_json([technician_payload(t) for t in technicians])
    else:
        say(*(technician_line(t) for t in technicians))
    return False


def show_technician(fx, args) -> bool:
    technician = fx.technician(args.id)
    if args.json:
        emit_json(technician.to_row())
    else:
        say(*technician_card(technician))
    return False


def update_technician(fx, args) -> bool:
    changes = {"name": args.name, "email": args.email, "phone": args.phone, "skills": args.skill}
    if args.hours is not None:
        changes["hours"] = args.hours
    technician = fx.update_technician(args.id, **changes)
    say(f"Updated {technician.id} {technician.name}")
    return True


def deactivate_technician(fx, args) -> bool:
    technician = fx.deactivate_technician(args.id)
    say(f"{technician.id} {technician.name} is no longer active")
    return True


def technician_orders(fx, args) -> bool:
    orders = fx.technician_orders(args.id)
    if args.json:
        emit_json([order_json(order) for order in orders])
    else:
        say(*(order_line(order) for order in orders))
    return False
