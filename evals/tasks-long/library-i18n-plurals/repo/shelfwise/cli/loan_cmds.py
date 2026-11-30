"""`shelfwise checkout`, `shelfwise renew` and `shelfwise checkin`."""

from shelfwise.cli.output import emit_json, say
from shelfwise.cli.routing import route_lines


def register(commands) -> None:
    checkout = commands.add_parser("checkout", help="lend a copy to a member")
    checkout.add_argument("barcode")
    checkout.add_argument("member")
    checkout.set_defaults(handler=checkout_copy)
    renew = commands.add_parser("renew", help="renew a loan")
    renew.add_argument("barcode")
    renew.set_defaults(handler=renew_loan)
    checkin = commands.add_parser("checkin", help="take a copy back")
    checkin.add_argument("barcode")
    checkin.add_argument("--branch", required=True)
    checkin.set_defaults(handler=checkin_copy)


def checkout_copy(library, args) -> bool:
    loan = library.checkout(args.barcode, args.member)
    if args.json:
        emit_json(loan.to_row())
        return True
    copy = library.copy(loan.copy_id)
    title = library.title(copy.title_id)
    member = library.member(loan.member_id)
    say(f"Checked out {copy.barcode} ({title.title}) to {member.name}, due {loan.due_on}.")
    return True


def renew_loan(library, args) -> bool:
    loan = library.renew(args.barcode)
    if args.json:
        emit_json(loan.to_row())
        return True
    copy = library.copy(loan.copy_id)
    left = library.loans.renewals_left(loan)
    say(f"Renewed {copy.barcode}, now due {loan.due_on}.", f"{left} renewals left.")
    return True


def checkin_copy(library, args) -> bool:
    result = library.checkin(args.barcode, args.branch)
    if args.json:
        emit_json(
            {
                "loan": result.loan.to_row(),
                "days_late": result.days_late,
                "blocked_until": result.blocked_until,
                "route": result.route.kind,
            }
        )
        return True
    title = library.title(result.copy.title_id)
    lines = [f"Checked in {result.copy.barcode} ({title.title})."]
    if result.days_late:
        lines.append(f"It was {result.days_late} days late.")
    if result.blocked_until:
        lines.append(f"{result.member.name}'s card is blocked until {result.blocked_until}.")
    lines.extend(route_lines(library, result.route))
    say(*lines)
    return True
