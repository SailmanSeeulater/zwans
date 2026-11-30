"""taskforge report summary/velocity/burndown/workload/aging."""

import sys

from taskforge.cli.output import add_project_option, emit_json
from taskforge.reports import (
    aging_report,
    burndown_report,
    render_aging,
    render_burndown,
    render_summary,
    render_velocity,
    render_workload,
    summary_report,
    velocity_report,
    workload_report,
)


def register(commands) -> None:
    report = commands.add_parser("report", help="reports")
    sub = report.add_subparsers(dest="report", required=True)

    summary = sub.add_parser("summary", help="issues per project and status")
    add_project_option(summary)
    summary.add_argument("--all", action="store_true", help="include archived projects")
    summary.set_defaults(handler=show_summary)

    velocity = sub.add_parser("velocity", help="points done per week")
    add_project_option(velocity)
    velocity.add_argument("--weeks", type=int, default=4)
    velocity.set_defaults(handler=show_velocity)

    burndown = sub.add_parser("burndown", help="points left in a milestone, day by day")
    burndown.add_argument("milestone")
    burndown.set_defaults(handler=show_burndown)

    sub.add_parser("workload", help="open issues per assignee").set_defaults(
        handler=show_workload
    )

    aging = sub.add_parser("aging", help="how long open issues have been open")
    add_project_option(aging)
    aging.set_defaults(handler=show_aging)


def out(args, report, render) -> bool:
    if args.json:
        emit_json(report.to_dict())
    else:
        sys.stdout.write(render(report))
    return False


def show_summary(tracker, args) -> bool:
    return out(args, summary_report(tracker, args.project, include_archived=args.all), render_summary)


def show_velocity(tracker, args) -> bool:
    return out(args, velocity_report(tracker, args.project, weeks=args.weeks), render_velocity)


def show_burndown(tracker, args) -> bool:
    return out(args, burndown_report(tracker, args.milestone), render_burndown)


def show_workload(tracker, args) -> bool:
    return out(args, workload_report(tracker), render_workload)


def show_aging(tracker, args) -> bool:
    return out(args, aging_report(tracker, args.project), render_aging)
