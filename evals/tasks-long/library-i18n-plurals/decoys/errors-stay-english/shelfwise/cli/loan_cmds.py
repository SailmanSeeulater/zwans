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
    say(
        args.t(
            "checkout.done",
            barcode=copy.barcode,
            title=title.title,
            member=member.name,
            due=loan.due_on,
        )
    )
    return True


def renew_loan(library, args) -> bool:
    loan = library.renew(args.barcode)
    if args.json:
        emit_json(loan.to_row())
        return True
    copy = library.copy(loan.copy_id)
    left = library.loans.renewals_left(loan)
    say(
        args.t("renew.done", barcode=copy.barcode, due=loan.due_on),
        args.t("renew.left", count=left),
    )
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
    t = args.t
    lines = [t("checkin.done", barcode=result.copy.barcode, title=title.title)]
    if result.days_late:
        lines.append(t("checkin.late", count=result.days_late))
    if result.blocked_until:
        lines.append(t("checkin.blocked", member=result.member.name, until=result.blocked_until))
    lines.extend(route_lines(library, result.route, t))
    say(*lines)
    return True
