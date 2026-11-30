"""`hirelane candidate ...`, tags, notes, referrals, search and forget."""

from hirelane.cli.output import candidate_card, candidate_line, emit_json, parse_amount, say


def register(commands) -> None:
    candidate = commands.add_parser("candidate", help="candidates")
    sub = candidate.add_subparsers(dest="candidate_command", required=True, metavar="ACTION")

    add = sub.add_parser("add", help="add a candidate")
    add.add_argument("name")
    _details(add)
    add.add_argument("--tag", action="append", default=[])
    add.set_defaults(handler=add_candidate)

    listing = sub.add_parser("list", help="list candidates")
    listing.add_argument("--all", action="store_true", help="include forgotten candidates")
    listing.add_argument("--tag")
    listing.set_defaults(handler=list_candidates)

    show = sub.add_parser("show", help="show a candidate")
    show.add_argument("candidate_id")
    show.set_defaults(handler=show_candidate)

    update = sub.add_parser("update", help="change a candidate")
    update.add_argument("candidate_id")
    update.add_argument("--name")
    _details(update)
    update.set_defaults(handler=update_candidate)

    tag = commands.add_parser("tag", help="tag candidates")
    tag.add_argument("candidate_ids", nargs="+", metavar="CANDIDATE")
    tag.add_argument("--with", dest="tags", action="append", required=True, metavar="TAG")
    tag.set_defaults(handler=tag_candidates)

    untag = commands.add_parser("untag", help="remove tags from a candidate")
    untag.add_argument("candidate_id")
    untag.add_argument("tags", nargs="+")
    untag.set_defaults(handler=untag_candidate)

    forget = commands.add_parser("forget", help="erase a candidate's personal data")
    forget.add_argument("candidate_id")
    forget.add_argument("--yes", action="store_true", help="don't ask")
    forget.set_defaults(handler=forget_candidate)

    note = commands.add_parser("note", help="notes about candidates")
    notes = note.add_subparsers(dest="note_command", required=True, metavar="ACTION")
    note_add = notes.add_parser("add")
    note_add.add_argument("candidate_id")
    note_add.add_argument("text")
    note_add.set_defaults(handler=add_note)
    note_edit = notes.add_parser("edit")
    note_edit.add_argument("note_id")
    note_edit.add_argument("text")
    note_edit.set_defaults(handler=edit_note)
    note_delete = notes.add_parser("delete")
    note_delete.add_argument("note_id")
    note_delete.set_defaults(handler=delete_note)
    note_list = notes.add_parser("list")
    note_list.add_argument("candidate_id")
    note_list.set_defaults(handler=list_notes)

    refer = commands.add_parser("refer", help="record a referral")
    refer.add_argument("candidate_id")
    refer.add_argument("--by", required=True)
    refer.add_argument("--job")
    refer.set_defaults(handler=refer_candidate)

    search = commands.add_parser("search", help="find candidates")
    search.add_argument("words", nargs="+")
    search.add_argument("--all", action="store_true", help="include forgotten candidates")
    search.set_defaults(handler=search_candidates)


def _details(parser) -> None:
    parser.add_argument("--email", action="append")
    parser.add_argument("--phone")
    parser.add_argument("--birth-date")
    parser.add_argument("--address")
    parser.add_argument("--salary", help="yearly salary expectation, like 55000 or 55k")
    parser.add_argument("--source")


def _changes(args) -> dict:
    changes = {}
    if getattr(args, "name", None) is not None and args.command == "candidate":
        if args.candidate_command == "update":
            changes["name"] = args.name
    if args.email is not None:
        changes["emails"] = args.email
    if args.phone is not None:
        changes["phone"] = args.phone
    if args.birth_date is not None:
        changes["birth_date"] = args.birth_date
    if args.address is not None:
        changes["address"] = args.address
    if args.salary is not None:
        changes["salary_expectation"] = parse_amount(args.salary) if args.salary else None
    if args.source is not None:
        changes["source"] = args.source
    return changes


def add_candidate(hl, args) -> bool:
    candidate = hl.add_candidate(args.name, tags=args.tag, **_changes(args))
    say(f"Added {candidate.id} {candidate.name}")
    return True


def list_candidates(hl, args) -> bool:
    if args.tag:
        candidates = hl.tagged(args.tag)
    else:
        candidates = hl.list_candidates(include_forgotten=args.all)
    if args.json:
        emit_json([candidate.to_dict() for candidate in candidates])
    else:
        say(*(candidate_line(candidate) for candidate in candidates))
    return False


def show_candidate(hl, args) -> bool:
    candidate = hl.candidate(args.candidate_id)
    if args.json:
        emit_json(candidate.to_dict())
        return False
    say(*candidate_card(candidate))
    for application in hl.applications(candidate_id=candidate.id):
        say(f"  {application.id}  {hl.job(application.job_id).title}  {application.stage}")
    return False


def update_candidate(hl, args) -> bool:
    candidate = hl.update_candidate(args.candidate_id, **_changes(args))
    say(f"Updated {candidate.id}")
    return True


def tag_candidates(hl, args) -> bool:
    if len(args.candidate_ids) == 1:
        hl.tag(args.candidate_ids[0], *args.tags)
    else:
        for tag in args.tags:
            hl.bulk_tag(args.candidate_ids, tag)
    say(f"Tagged {', '.join(args.candidate_ids)}")
    return True


def untag_candidate(hl, args) -> bool:
    hl.untag(args.candidate_id, *args.tags)
    say(f"Untagged {args.candidate_id}")
    return True


def forget_candidate(hl, args) -> bool:
    candidate = hl.forget_candidate(args.candidate_id)
    say(f"Forgot {candidate.id}")
    return True


def add_note(hl, args) -> bool:
    note = hl.add_note(args.candidate_id, args.text)
    say(f"Added {note.id}")
    return True


def edit_note(hl, args) -> bool:
    note = hl.edit_note(args.note_id, args.text)
    say(f"Edited {note.id}")
    return True


def delete_note(hl, args) -> bool:
    hl.delete_note(args.note_id)
    say(f"Deleted {args.note_id}")
    return True


def list_notes(hl, args) -> bool:
    notes = hl.notes(args.candidate_id)
    if args.json:
        emit_json([note.to_dict() for note in notes])
    else:
        say(*(f"{note.id:<5} {note.at}  {note.text}" for note in notes))
    return False


def refer_candidate(hl, args) -> bool:
    referral = hl.add_referral(args.candidate_id, args.by, args.job)
    say(f"Added {referral.id}")
    return True


def search_candidates(hl, args) -> bool:
    found = hl.search(" ".join(args.words), include_forgotten=args.all)
    if args.json:
        emit_json([candidate.to_dict() for candidate in found])
    else:
        say(*(candidate_line(candidate) for candidate in found))
    return False
