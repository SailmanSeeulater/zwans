"""`hirelane job ...` and `hirelane board`."""

from hirelane.cli.output import emit_json, job_line, say


def register(commands) -> None:
    job = commands.add_parser("job", help="job openings")
    sub = job.add_subparsers(dest="job_command", required=True, metavar="ACTION")

    add = sub.add_parser("add", help="open a job")
    add.add_argument("title")
    add.add_argument("--department", default="")
    add.add_argument("--location", default="")
    add.add_argument("--openings", type=int, default=1)
    add.add_argument("--manager", default="")
    add.set_defaults(handler=add_job)

    listing = sub.add_parser("list", help="list jobs")
    listing.add_argument("--status", choices=("open", "closed"))
    listing.set_defaults(handler=list_jobs)

    show = sub.add_parser("show", help="show a job")
    show.add_argument("job_id")
    show.set_defaults(handler=show_job)

    update = sub.add_parser("update", help="change a job")
    update.add_argument("job_id")
    update.add_argument("--title")
    update.add_argument("--department")
    update.add_argument("--location")
    update.add_argument("--openings", type=int)
    update.add_argument("--manager")
    update.set_defaults(handler=update_job)

    close = sub.add_parser("close", help="close a job")
    close.add_argument("job_id")
    close.set_defaults(handler=close_job)

    reopen = sub.add_parser("reopen", help="reopen a job")
    reopen.add_argument("job_id")
    reopen.set_defaults(handler=reopen_job)

    board = commands.add_parser("board", help="a job's applications by stage")
    board.add_argument("job_id")
    board.set_defaults(handler=show_board)


def add_job(hl, args) -> bool:
    job = hl.add_job(
        args.title,
        department=args.department,
        location=args.location,
        openings=args.openings,
        hiring_manager=args.manager,
    )
    say(f"Added {job.id} {job.title}")
    return True


def list_jobs(hl, args) -> bool:
    jobs = hl.list_jobs(args.status)
    if args.json:
        emit_json([job.to_dict() for job in jobs])
    else:
        say(*(job_line(job) for job in jobs))
    return False


def show_job(hl, args) -> bool:
    job = hl.job(args.job_id)
    if args.json:
        emit_json(job.to_dict())
        return False
    say(f"{job.title}  [{job.id}]  {job.status}")
    for label, value in (
        ("department", job.department),
        ("location", job.location),
        ("manager", job.hiring_manager),
    ):
        if value:
            say(f"  {label:<10} {value}")
    say(f"  openings   {job.openings}  (hired {hl.jobs.hires(job.id)})")
    return False


def update_job(hl, args) -> bool:
    changes = {
        key: value
        for key, value in (
            ("title", args.title),
            ("department", args.department),
            ("location", args.location),
            ("openings", args.openings),
            ("hiring_manager", args.manager),
        )
        if value is not None
    }
    job = hl.update_job(args.job_id, **changes)
    say(f"Updated {job.id}")
    return True


def close_job(hl, args) -> bool:
    job = hl.close_job(args.job_id)
    say(f"Closed {job.id}")
    return True


def reopen_job(hl, args) -> bool:
    job = hl.reopen_job(args.job_id)
    say(f"Reopened {job.id}")
    return True


def show_board(hl, args) -> bool:
    board = hl.board(args.job_id)
    if args.json:
        emit_json(board)
        return False
    for stage, application_ids in board.items():
        if application_ids:
            say(f"{stage:<10} {' '.join(application_ids)}")
    return False
