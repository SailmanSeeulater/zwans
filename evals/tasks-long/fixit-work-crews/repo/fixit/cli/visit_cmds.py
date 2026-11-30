"""fixit visit ... and fixit part ..."""

from fixit.cli.output import emit_json, say, visit_line
from fixit.payloads import visit_payload


def register(commands) -> None:
    visit = commands.add_parser("visit", help="visits")
    sub = visit.add_subparsers(dest="action", required=True)

    add = sub.add_parser("add")
    add.add_argument("order")
    add.add_argument("start", help="like 2026-03-02T09:00")
    add.add_argument("--minutes", type=int, default=60)
    add.set_defaults(handler=add_visit)

    listing = sub.add_parser("list")
    listing.add_argument("--order")
    listing.add_argument("--technician")
    listing.add_argument("--status", choices=("booked", "done", "cancelled"))
    listing.set_defaults(handler=list_visits)

    move = sub.add_parser("move")
    move.add_argument("id")
    move.add_argument("start")
    move.add_argument("--minutes", type=int)
    move.set_defaults(handler=move_visit)

    done = sub.add_parser("done")
    done.add_argument("id")
    done.add_argument("--worked", type=int, help="minutes actually worked")
    done.set_defaults(handler=complete_visit)

    cancel = sub.add_parser("cancel")
    cancel.add_argument("id")
    cancel.set_defaults(handler=cancel_visit)

    part = commands.add_parser("part", help="parts used on orders")
    sub = part.add_subparsers(dest="action", required=True)
    use = sub.add_parser("use")
    use.add_argument("order")
    use.add_argument("part")
    use.add_argument("--qty", type=int, default=1)
    use.add_argument("--technician")
    use.set_defaults(handler=use_part)


def add_visit(fx, args) -> bool:
    visit = fx.schedule_visit(args.order, args.start, args.minutes)
    say(f"Booked {visit.id} for {visit.order_id} at {visit.start}")
    return True


def list_visits(fx, args) -> bool:
    visits = fx.visits(order_id=args.order, technician_id=args.technician, status=args.status)
    if args.json:
        emit_json([visit_payload(visit) for visit in visits])
    else:
        say(*(visit_line(visit) for visit in visits))
    return False


def move_visit(fx, args) -> bool:
    visit = fx.reschedule_visit(args.id, args.start, args.minutes)
    say(f"{visit.id} is now at {visit.start}")
    return True


def complete_visit(fx, args) -> bool:
    visit = fx.complete_visit(args.id, args.worked)
    say(f"{visit.id} done ({visit.worked} min)")
    return True


def cancel_visit(fx, args) -> bool:
    visit = fx.cancel_visit(args.id)
    say(f"{visit.id} cancelled")
    return True


def use_part(fx, args) -> bool:
    use = fx.use_part(args.order, args.part, args.qty, args.technician)
    say(f"{use.quantity} x {use.part} on {use.order_id}")
    return True
