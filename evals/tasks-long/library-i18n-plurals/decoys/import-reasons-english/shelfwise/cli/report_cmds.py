"""`shelfwise report ...`. Periods default to the current month up to today."""

import dataclasses

from shelfwise import reports
from shelfwise.cli.output import day_arg, emit_json, month_start
from shelfwise.errors import InvalidValue


def register(commands) -> None:
    report = commands.add_parser("report", help="reports")
    sub = report.add_subparsers(dest="report", required=True)
    for name, helptext in (
        ("circulation", "checkouts, returns and holds per branch"),
        ("popular", "the most borrowed titles"),
    ):
        parser = sub.add_parser(name, help=helptext)
        parser.add_argument("--from", dest="start")
        parser.add_argument("--to", dest="end")
        if name == "popular":
            parser.add_argument("--limit", type=int, default=10)
        parser.set_defaults(handler=run_report)
    late = sub.add_parser("overdue", help="what is overdue")
    late.add_argument("--on")
    late.set_defaults(handler=run_report)
    queue = sub.add_parser("holds", help="titles people are waiting for")
    queue.set_defaults(handler=run_report)


def _period(library, args):
    today = library.today()
    start = day_arg(args.start, month_start(today))
    end = day_arg(args.end, today)
    if end < start:
        raise InvalidValue("error.period_backwards")
    return start, end


def run_report(library, args) -> bool:
    if args.report == "circulation":
        report = reports.circulation(library, *_period(library, args))
        text = reports.render_circulation(report, args.t.language)
    elif args.report == "popular":
        report = reports.popular(library, *_period(library, args), limit=args.limit)
        text = reports.render_popular(report, args.t.language)
    elif args.report == "overdue":
        report = reports.overdue(library, day_arg(args.on, library.today()))
        text = reports.render_overdue(report, args.t.language)
    else:
        report = reports.holds_queue(library)
        text = reports.render_holds(report, args.t.language)
    if args.json:
        emit_json(dataclasses.asdict(report))
    else:
        print(text, end="")
    return False
