"""`shelfwise daily` and `shelfwise deliver`."""

from pathlib import Path

from shelfwise.cli.output import emit_json, say
from shelfwise.jobs.daily import run_daily
from shelfwise.jobs.deliver import deliver


def register(commands) -> None:
    daily = commands.add_parser("daily", help="write due-soon and overdue notices, expire holds")
    daily.set_defaults(handler=daily_run)
    send = commands.add_parser("deliver", help="drop unsent notices in an outbox folder")
    send.add_argument("folder", type=Path)
    send.set_defaults(handler=deliver_notices)


def daily_run(library, args) -> bool:
    run = run_daily(library)
    if args.json:
        emit_json(
            {
                "due_soon": [n.id for n in run.due_soon],
                "overdue": [n.id for n in run.overdue],
                "expired": [h.id for h in run.expired],
            }
        )
        return True
    say(
        args.t("daily.due_soon", count=len(run.due_soon)),
        args.t("daily.overdue", count=len(run.overdue)),
        args.t("daily.expired", count=len(run.expired)),
    )
    return True


def deliver_notices(library, args) -> bool:
    written = deliver(library, args.folder)
    if args.json:
        emit_json([str(path) for path in written])
        return True
    say(args.t("deliver.done", count=len(written), folder=args.folder))
    return True
