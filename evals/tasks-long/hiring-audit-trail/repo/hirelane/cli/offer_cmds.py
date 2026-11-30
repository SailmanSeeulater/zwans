"""`hirelane offer ...`."""

from hirelane.cli.output import emit_json, offer_line, parse_amount, say


def register(commands) -> None:
    offer = commands.add_parser("offer", help="offers")
    sub = offer.add_subparsers(dest="offer_command", required=True, metavar="ACTION")

    create = sub.add_parser("create", help="draft an offer")
    create.add_argument("application_id")
    create.add_argument("--salary", required=True, help="yearly, like 60000 or 60k")
    create.add_argument("--start", required=True, help="start date, YYYY-MM-DD")
    create.set_defaults(handler=create_offer)

    for action, handler in (
        ("send", send_offer),
        ("accept", accept_offer),
        ("decline", decline_offer),
        ("withdraw", withdraw_offer),
    ):
        parser = sub.add_parser(action, help=f"{action} an offer")
        parser.add_argument("offer_id")
        parser.set_defaults(handler=handler)

    listing = sub.add_parser("list", help="list offers")
    listing.add_argument("--application")
    listing.set_defaults(handler=list_offers)


def create_offer(hl, args) -> bool:
    offer = hl.create_offer(args.application_id, parse_amount(args.salary), args.start)
    say(f"Added {offer.id}")
    return True


def send_offer(hl, args) -> bool:
    offer = hl.send_offer(args.offer_id)
    say(f"Sent {offer.id}")
    return True


def accept_offer(hl, args) -> bool:
    offer = hl.accept_offer(args.offer_id)
    say(f"{offer.id} accepted")
    return True


def decline_offer(hl, args) -> bool:
    offer = hl.decline_offer(args.offer_id)
    say(f"{offer.id} declined")
    return True


def withdraw_offer(hl, args) -> bool:
    offer = hl.withdraw_offer(args.offer_id)
    say(f"{offer.id} withdrawn")
    return True


def list_offers(hl, args) -> bool:
    offers = hl.offers(args.application)
    if args.json:
        emit_json([offer.to_dict() for offer in offers])
    else:
        say(*(offer_line(offer) for offer in offers))
    return False
