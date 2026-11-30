"""`shelfwise title ...`, `shelfwise copy ...` and `shelfwise search`."""

from shelfwise.cli.output import COPY_STATUS, emit_json, say


def register(commands) -> None:
    title = commands.add_parser("title", help="titles in the catalogue")
    sub = title.add_subparsers(dest="action", required=True)
    add = sub.add_parser("add", help="add a title")
    add.add_argument("title")
    add.add_argument("--author", default="")
    add.add_argument("--isbn", default="")
    add.add_argument("--year")
    add.add_argument("--subject", action="append", default=[])
    add.set_defaults(handler=add_title)
    show = sub.add_parser("show", help="show a title and its copies")
    show.add_argument("title_id")
    show.set_defaults(handler=show_title)
    listing = sub.add_parser("list", help="list every title")
    listing.set_defaults(handler=list_titles)
    edit = sub.add_parser("edit", help="change a title")
    edit.add_argument("title_id")
    edit.add_argument("--title")
    edit.add_argument("--author")
    edit.add_argument("--isbn")
    edit.add_argument("--year")
    edit.add_argument("--subject", action="append")
    edit.set_defaults(handler=edit_title)

    copy = commands.add_parser("copy", help="copies of titles")
    csub = copy.add_subparsers(dest="action", required=True)
    cadd = csub.add_parser("add", help="add a copy")
    cadd.add_argument("title_id")
    cadd.add_argument("--branch", required=True)
    cadd.add_argument("--barcode")
    cadd.set_defaults(handler=add_copy)
    cshow = csub.add_parser("show", help="show a copy")
    cshow.add_argument("barcode")
    cshow.set_defaults(handler=show_copy)
    lost = csub.add_parser("lost", help="mark a copy lost")
    lost.add_argument("barcode")
    lost.set_defaults(handler=copy_lost)
    withdraw = csub.add_parser("withdraw", help="take a copy out of the collection")
    withdraw.add_argument("barcode")
    withdraw.set_defaults(handler=withdraw_copy)

    search = commands.add_parser("search", help="search the catalogue")
    search.add_argument("words", nargs="+")
    search.set_defaults(handler=search_titles)


def add_title(library, args) -> bool:
    title = library.add_title(
        args.title, author=args.author, isbn=args.isbn, year=args.year, subjects=args.subject
    )
    if args.json:
        emit_json(title.to_row())
    else:
        say(f"Added {title.id}: {title.title}.")
    return True


def show_title(library, args) -> bool:
    title = library.title(args.title_id)
    copies = library.catalogue.copies_of(title.id)
    waiting = library.holds.queue(title.id)
    if args.json:
        emit_json(
            {**title.to_row(), "copies": [c.to_row() for c in copies], "waiting": len(waiting)}
        )
        return False
    lines = [f"{title.title}  [{title.id}]"]
    if title.author:
        lines.append(f"  by {title.author}")
    if title.year:
        lines.append(f"  published {title.year}")
    if title.isbn:
        lines.append(f"  ISBN {title.isbn}")
    if title.subjects:
        lines.append(f"  subjects: {', '.join(title.subjects)}")
    available, total = library.availability(title.id)
    lines.append(f"  {available} of {total} copies on the shelf")
    for copy in copies:
        branch = library.branch(copy.branch)
        lines.append(f"    {copy.barcode:<12} {COPY_STATUS[copy.status]:<18} {branch.name}")
    if waiting:
        lines.append(f"  {len(waiting)} members are waiting")
    say(*lines)
    return False


def list_titles(library, args) -> bool:
    titles = library.catalogue.titles()
    if args.json:
        emit_json([t.to_row() for t in titles])
        return False
    if not titles:
        say("The catalogue is empty.")
    for title in titles:
        say(f"{title.id:<6} {title.label}")
    return False


def edit_title(library, args) -> bool:
    title = library.edit_title(
        args.title_id,
        title=args.title,
        author=args.author,
        isbn=args.isbn,
        year=args.year,
        subjects=args.subject,
    )
    if args.json:
        emit_json(title.to_row())
    else:
        say(f"Updated {title.id}.")
    return True


def add_copy(library, args) -> bool:
    copy = library.add_copy(args.title_id, args.branch, args.barcode)
    if args.json:
        emit_json(copy.to_row())
        return True
    title = library.title(copy.title_id)
    branch = library.branch(copy.branch)
    say(f"Added copy {copy.barcode} of {title.title} at {branch.name}.")
    return True


def show_copy(library, args) -> bool:
    copy = library.copy(args.barcode)
    loan = library.loans.open_for_copy(copy.id)
    if args.json:
        emit_json({**copy.to_row(), "loan": loan.to_row() if loan else None})
        return False
    title = library.title(copy.title_id)
    lines = [
        f"{copy.barcode}: {title.title}",
        f"  status: {COPY_STATUS[copy.status]}",
        f"  at: {library.branch(copy.branch).name}",
        f"  home: {library.branch(copy.home_branch).name}",
    ]
    if loan is not None:
        member = library.member(loan.member_id)
        lines.append(f"  on loan to {member.name}, due {loan.due_on}")
    say(*lines)
    return False


def copy_lost(library, args) -> bool:
    copy = library.mark_lost(args.barcode)
    say(f"Marked {copy.barcode} as lost.")
    return True


def withdraw_copy(library, args) -> bool:
    copy = library.withdraw(args.barcode)
    say(f"Withdrew {copy.barcode}.")
    return True


def search_titles(library, args) -> bool:
    text = " ".join(args.words)
    titles = library.search(text)
    if args.json:
        emit_json([t.to_row() for t in titles])
        return False
    if not titles:
        say(f"Nothing matches '{text}'.")
    for title in titles:
        available, total = library.availability(title.id)
        say(f"{title.id:<6} {title.label}  ({available} of {total} copies on the shelf)")
    return False
