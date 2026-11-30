"""`fieldbook report ...`, `fieldbook due` and `fieldbook digest`"""

from fieldbook.cli import args as types
from fieldbook.cli.output import show
from fieldbook.jobs.digest import digest
from fieldbook.reports import findings as findings_report
from fieldbook.reports import inspectors as inspectors_report
from fieldbook.reports import regions as regions_report
from fieldbook.reports import sites as sites_report
from fieldbook.reports.tables import render_table


def register(commands) -> None:
    report = commands.add_parser("report", help="reports").add_subparsers(
        dest="report", required=True, metavar="REPORT"
    )
    findings = report.add_parser("findings", help="open findings by severity, per site")
    findings.add_argument("--region")
    findings.set_defaults(run=run_findings)
    sites = report.add_parser("sites", help="inspections per site")
    sites.add_argument("--region")
    sites.set_defaults(run=run_sites)
    workload = report.add_parser("workload", help="planned and overdue work per inspector")
    workload.add_argument("--on", type=types.day)
    workload.set_defaults(run=run_workload)
    report.add_parser("regions", help="sites and findings per region").set_defaults(
        run=run_regions
    )

    due = commands.add_parser("due", help="planned inspections that are due")
    due.add_argument("--on", type=types.day)
    due.add_argument("--within", type=int, default=0, help="days ahead to include")
    due.add_argument("--inspector", type=types.inspector_id)
    due.set_defaults(run=run_due)

    morning = commands.add_parser("digest", help="what's due and late, per inspector")
    morning.add_argument("--on", type=types.day)
    morning.set_defaults(run=run_digest)


def run_findings(fb, args) -> int:
    rows = findings_report.open_findings_report(fb, region=args.region)
    show(args, rows, findings_report.render(rows))
    return 0


def run_sites(fb, args) -> int:
    rows = sites_report.site_summary(fb, region=args.region)
    show(args, rows, sites_report.render(rows))
    return 0


def run_workload(fb, args) -> int:
    rows = inspectors_report.workload_report(fb, on=args.on)
    show(args, rows, inspectors_report.render(rows))
    return 0


def run_regions(fb, args) -> int:
    rows = regions_report.region_report(fb)
    show(args, rows, regions_report.render(rows))
    return 0


def run_due(fb, args) -> int:
    items = fb.due(on=args.on, inspector_id=args.inspector, within_days=args.within)
    data = [{"inspection": item.inspection.id, "site": item.inspection.site_id,
             "site_name": item.site_name, "scheduled": item.inspection.scheduled,
             "days_late": item.days_late} for item in items]
    rows = [[d["inspection"], d["site_name"], d["scheduled"], d["days_late"]] for d in data]
    show(args, data, render_table(["inspection", "site", "scheduled", "days late"], rows))
    return 0


def run_digest(fb, args) -> int:
    text = digest(fb, on=args.on)
    show(args, {"digest": text}, text)
    return 0
