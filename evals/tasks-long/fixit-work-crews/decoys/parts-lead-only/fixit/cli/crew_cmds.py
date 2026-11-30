"""fixit crew add|remove|lead ORDER TECH"""

from fixit.cli.output import crew_line, say


def register(commands) -> None:
    crew = commands.add_parser("crew", help="change an order's crew")
    sub = crew.add_subparsers(dest="action", required=True)
    for name, handler, text in (
        ("add", add_member, "add a technician at the end of the crew"),
        ("remove", remove_member, "take a technician off the crew"),
        ("lead", make_lead, "make a member the lead"),
    ):
        command = sub.add_parser(name, help=text)
        command.add_argument("id")
        command.add_argument("technician", help="a technician id or name")
        command.set_defaults(handler=handler)


def _change(fx, args, method) -> bool:
    technician_id = fx.technicians.find(args.technician).id
    order = method(args.id, technician_id)
    say(f"{order.id}  {crew_line(fx, order)}")
    return True


def add_member(fx, args) -> bool:
    return _change(fx, args, fx.add_to_crew)


def remove_member(fx, args) -> bool:
    return _change(fx, args, fx.remove_from_crew)


def make_lead(fx, args) -> bool:
    return _change(fx, args, fx.set_lead)
