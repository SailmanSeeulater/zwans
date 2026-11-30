"""`hirelane report ...`."""

from dataclasses import asdict

from hirelane import reports
from hirelane.cli.output import emit_json, say


def register(commands) -> None:
    report = commands.add_parser("report", help="reports")
    kinds = report.add_subparsers(dest="report_kind", required=True, metavar="REPORT")
    funnel = kinds.add_parser("funnel", help="how far applications get")
    funnel.add_argument("--job")
    funnel.set_defaults(handler=funnel_report)
    stages = kinds.add_parser("stages", help="average days in each stage")
    stages.add_argument("--job")
    stages.set_defaults(handler=stages_report)
    kinds.add_parser("sources", help="source of hire").set_defaults(handler=sources_report)
    kinds.add_parser("interviewers", help="interviews per interviewer").set_defaults(
        handler=interviewers_report
    )
    kinds.add_parser("openings", help="jobs, openings and hires").set_defaults(
        handler=openings_report
    )


def funnel_report(hl, args) -> bool:
    result = reports.funnel(hl, args.job)
    if args.json:
        emit_json(result.to_dict())
    else:
        print(reports.render_funnel(result), end="")
    return False


def stages_report(hl, args) -> bool:
    rows = reports.time_in_stage(hl, args.job)
    if args.json:
        emit_json([asdict(row) for row in rows])
    else:
        print(reports.render_time_in_stage(rows), end="")
    return False


def sources_report(hl, args) -> bool:
    rows = reports.sources(hl)
    if args.json:
        emit_json([asdict(row) for row in rows])
    else:
        print(reports.render_sources(rows), end="")
    return False


def interviewers_report(hl, args) -> bool:
    rows = reports.interviewers(hl)
    if args.json:
        emit_json([asdict(row) for row in rows])
    else:
        print(reports.render_interviewers(rows), end="")
    return False


def openings_report(hl, args) -> bool:
    rows = reports.openings(hl)
    if args.json:
        emit_json([asdict(row) for row in rows])
    else:
        say(reports.render_openings(rows).rstrip("\n"))
    return False
