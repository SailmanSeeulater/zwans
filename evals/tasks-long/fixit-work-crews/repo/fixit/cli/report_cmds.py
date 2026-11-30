"""fixit report workload|sla|buildings|parts"""

from datetime import date

from fixit.cli.output import emit_json, say
from fixit.reports import buildings, parts, sla, workload


def _day(text: str) -> date:
    return date.fromisoformat(text)


def register(commands) -> None:
    report = commands.add_parser("report", help="reports")
    sub = report.add_subparsers(dest="kind", required=True)
    for name in ("workload", "sla"):
        command = sub.add_parser(name)
        command.add_argument("--from", dest="start", type=_day)
        command.add_argument("--to", dest="end", type=_day)
        command.set_defaults(handler=show_report)
    for name in ("buildings", "parts"):
        sub.add_parser(name).set_defaults(handler=show_report)


def show_report(fx, args) -> bool:
    if args.kind == "workload":
        rows = workload.workload(fx, args.start, args.end)
        data, text = workload.to_dict(rows), workload.render(rows)
    elif args.kind == "sla":
        result = sla.sla_report(fx, args.start, args.end)
        data, text = sla.to_dict(result), sla.render(result)
    elif args.kind == "buildings":
        rows = buildings.open_by_building(fx)
        data, text = buildings.to_dict(rows), buildings.render(rows)
    else:
        result = parts.parts_report(fx)
        data, text = result, parts.render(result)
    if args.json:
        emit_json(data)
    else:
        say(text)
    return False
