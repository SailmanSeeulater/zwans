"""`hirelane apply`, `move`, `reject`, `withdraw` and `applications`."""

from hirelane.cli.output import application_line, emit_json, say


def register(commands) -> None:
    apply = commands.add_parser("apply", help="apply a candidate for a job")
    apply.add_argument("candidate_id")
    apply.add_argument("job_id")
    apply.set_defaults(handler=apply_for_job)

    move = commands.add_parser("move", help="move an application to another open stage")
    move.add_argument("application_id")
    move.add_argument("stage")
    move.set_defaults(handler=move_application)

    reject = commands.add_parser("reject", help="reject applications")
    reject.add_argument("application_ids", nargs="+", metavar="APPLICATION")
    reject.add_argument("--reason", default="")
    reject.set_defaults(handler=reject_applications)

    withdraw = commands.add_parser("withdraw", help="the candidate pulled out")
    withdraw.add_argument("application_id")
    withdraw.set_defaults(handler=withdraw_application)

    listing = commands.add_parser("applications", help="list applications")
    listing.add_argument("--job")
    listing.add_argument("--candidate")
    listing.add_argument("--stage")
    listing.set_defaults(handler=list_applications)

    show = commands.add_parser("application", help="show an application and its stages")
    show.add_argument("application_id")
    show.set_defaults(handler=show_application)


def apply_for_job(hl, args) -> bool:
    application = hl.apply(args.candidate_id, args.job_id)
    say(f"Added {application.id} ({application.candidate_id} -> {application.job_id})")
    return True


def move_application(hl, args) -> bool:
    application = hl.move(args.application_id, args.stage)
    say(f"{application.id} is now {application.stage}")
    return True


def reject_applications(hl, args) -> bool:
    if len(args.application_ids) == 1:
        rejected = [hl.reject(args.application_ids[0], args.reason)]
    else:
        rejected = hl.bulk_reject(args.application_ids, args.reason)
    say(f"Rejected {', '.join(application.id for application in rejected)}")
    return True


def withdraw_application(hl, args) -> bool:
    application = hl.withdraw(args.application_id)
    say(f"{application.id} is now withdrawn")
    return True


def list_applications(hl, args) -> bool:
    applications = hl.applications(args.candidate, args.job, args.stage)
    if args.json:
        emit_json([application.to_dict() for application in applications])
    else:
        say(*(application_line(application) for application in applications))
    return False


def show_application(hl, args) -> bool:
    application = hl.application(args.application_id)
    if args.json:
        emit_json(application.to_dict())
        return False
    say(application_line(application))
    for change in application.stage_changes():
        say(f"  {change.at}  {change.stage}")
    return False
