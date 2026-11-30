"""`shelfwise member ...`, `shelfwise loans`, `shelfwise holds` and `shelfwise notices`."""

from shelfwise.cli.output import emit_json, say


def register(commands) -> None:
    member = commands.add_parser("member", help="members")
    sub = member.add_subparsers(dest="action", required=True)
    add = sub.add_parser("add", help="register a member")
    add.add_argument("name")
    add.add_argument("--card", required=True)
    add.add_argument("--email", default="")
    add.add_argument("--branch")
    add.add_argument("--language", help="the language for their notices")
    add.set_defaults(handler=add_member)
    show = sub.add_parser("show", help="show a member")
    show.add_argument("member")
    show.set_defaults(handler=show_member)
    listing = sub.add_parser("list", help="list members")
    listing.add_argument("--all", action="store_true", help="include members who left")
    listing.set_defaults(handler=list_members)
    edit = sub.add_parser("edit", help="change a member's details")
    edit.add_argument("member")
    edit.add_argument("--name")
    edit.add_argument("--email")
    edit.add_argument("--branch")
    edit.add_argument(
        "--language", help="the language for their notices (`default`: the library's)"
    )
    edit.set_defaults(handler=edit_member)
    leave = sub.add_parser("leave", help="record that a member has left")
    leave.add_argument("member")
    leave.set_defaults(handler=member_leaves)
    unblock = sub.add_parser("unblock", help="lift a block on a card")
    unblock.add_argument("member")
    unblock.set_defaults(handler=unblock_member)

    loans = commands.add_parser("loans", help="what a member has on loan")
    loans.add_argument("member")
    loans.add_argument("--all", action="store_true", help="include returned items")
    loans.set_defaults(handler=list_loans)
    holds = commands.add_parser("holds", help="a member's holds")
    holds.add_argument("member")
    holds.set_defaults(handler=list_holds)
    notices = commands.add_parser("notices", help="notices written, for one member or all")
    notices.add_argument("member", nargs="?")
    notices.add_argument("--show", help="print one notice in full")
    notices.set_defaults(handler=list_notices)


def add_member(library, args) -> bool:
    member = library.add_member(args.name, args.card, args.email, args.branch, args.language)
    if args.json:
        emit_json(member.to_row())
    else:
        say(args.t("member.added", id=member.id, name=member.name, card=member.card))
    return True


def show_member(library, args) -> bool:
    member = library.member(args.member)
    loans = library.loans_of(member.id)
    holds = library.holds_of(member.id)
    if args.json:
        emit_json({**member.to_row(), "loans": len(loans), "holds": len(holds)})
        return False
    t = args.t
    lines = [f"{member.name}  [{member.id}]", "  " + t("member.card", card=member.card)]
    if member.email:
        lines.append("  " + t("member.email", email=member.email))
    if member.branch_id:
        lines.append("  " + t("member.branch", branch=library.branch(member.branch_id).name))
    if member.language:
        lines.append("  " + t("member.language", language=member.language))
    if member.joined_on:
        lines.append("  " + t("member.joined", date=member.joined_on))
    if member.blocked_on(library.today()):
        lines.append("  " + t("member.blocked", date=member.blocked_until))
    if not member.active:
        lines.append("  " + t("member.left"))
    lines.append("  " + t("member.loans", count=len(loans)))
    lines.append("  " + t("member.holds", count=len(holds)))
    say(*lines)
    return False


def list_members(library, args) -> bool:
    members = library.members.all(include_left=args.all)
    if args.json:
        emit_json([m.to_row() for m in members])
        return False
    if not members:
        say(args.t("member.none"))
    today = library.today()
    for member in members:
        flags = []
        if member.blocked_on(today):
            flags.append(args.t("member.blocked_flag"))
        if not member.active:
            flags.append(args.t("member.left_flag"))
        line = f"{member.id:<6} {member.card:<15} {member.name}"
        say("  ".join([line, *flags]))
    return False


def edit_member(library, args) -> bool:
    language = "" if args.language == "default" else args.language
    member = library.update_member(
        args.member, name=args.name, email=args.email, branch=args.branch, language=language
    )
    if args.json:
        emit_json(member.to_row())
    else:
        say(args.t("member.updated", id=member.id))
    return True


def member_leaves(library, args) -> bool:
    member = library.member_leaves(args.member)
    say(args.t("member.recorded_leaving", name=member.name))
    return True


def unblock_member(library, args) -> bool:
    member = library.unblock(args.member)
    say(args.t("member.unblocked", name=member.name))
    return True


def list_loans(library, args) -> bool:
    member = library.member(args.member)
    loans = library.loans_of(member.id, include_returned=args.all)
    if args.json:
        emit_json([loan.to_row() for loan in loans])
        return False
    if not loans:
        say(args.t("loans.none", name=member.name))
    today = library.today()
    for loan in loans:
        copy = library.copy(loan.copy_id)
        title = library.title(copy.title_id)
        if loan.returned_on:
            returned = args.t("loans.returned", date=loan.returned_on)
            say(f"{copy.barcode:<12} {title.title}  {returned}")
            continue
        line = f"{copy.barcode:<12} {title.title}  " + args.t("loans.due", date=loan.due_on)
        late = loan.days_overdue(today)
        if late:
            line += "  " + args.t("loans.late", count=late)
        say(line)
    return False


def list_holds(library, args) -> bool:
    member = library.member(args.member)
    holds = library.holds_of(member.id)
    if args.json:
        emit_json([hold.to_row() for hold in holds])
        return False
    if not holds:
        say(args.t("holds.none", name=member.name))
    for hold in holds:
        title = library.title(hold.title_id)
        branch = library.branch(hold.pickup_branch)
        status = args.t(f"status.hold.{hold.status}")
        line = f"{hold.id:<6} {title.title}  " + args.t(
            "holds.line", status=status, branch=branch.name
        )
        if hold.status == "ready":
            line += " " + args.t("holds.until", date=hold.ready_until)
        say(line)
    return False


def list_notices(library, args) -> bool:
    if args.show:
        notice = library.notices.get(args.show)
        if args.json:
            emit_json(notice.to_row())
        else:
            say(notice.subject, "", notice.body)
        return False
    notices = library.notices_of(args.member)
    if args.json:
        emit_json([n.to_row() for n in notices])
        return False
    if not notices:
        say(args.t("notices.none"))
    for notice in notices:
        member = library.member(notice.member_id)
        created = args.t.date(notice.created_on)
        say(f"{notice.id:<6} {created}  {member.name}: {notice.subject}")
    return False
