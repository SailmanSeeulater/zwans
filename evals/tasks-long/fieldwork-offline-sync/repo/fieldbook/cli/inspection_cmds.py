"""`fieldbook inspection ...`"""

from fieldbook.cli import args as types
from fieldbook.cli.output import describe, show
from fieldbook.io.text_report import inspection_report
from fieldbook.reports.tables import render_table

FIELDS = ["id", "site_id", "asset_id", "template_id", "inspector_id", "scheduled", "status",
          "completed_on", "answers", "score"]


def register(commands) -> None:
    inspection = commands.add_parser("inspection", help="inspections").add_subparsers(
        dest="action", required=True, metavar="ACTION"
    )

    plan = inspection.add_parser("plan", help="plan an inspection")
    plan.add_argument("site", type=types.site_id)
    plan.add_argument("template", type=types.template_id)
    plan.add_argument("--asset", type=types.asset_id)
    plan.add_argument("--inspector", type=types.inspector_id)
    plan.add_argument("--date", type=types.day)
    plan.set_defaults(run=plan_inspection, writes=True)

    listing = inspection.add_parser("list", help="list inspections")
    listing.add_argument("--site", type=types.site_id)
    listing.add_argument("--status", choices=["planned", "done", "cancelled"])
    listing.add_argument("--inspector", type=types.inspector_id)
    listing.set_defaults(run=list_inspections)

    view = inspection.add_parser("show", help="show an inspection")
    view.add_argument("inspection", type=types.inspection_id)
    view.set_defaults(run=show_inspection)

    answer = inspection.add_parser("answer", help="answer questions: KEY=VALUE ...")
    answer.add_argument("inspection", type=types.inspection_id)
    answer.add_argument("answers", nargs="+", type=types.answer)
    answer.set_defaults(run=answer_inspection, writes=True)

    complete = inspection.add_parser("complete", help="mark an inspection done")
    complete.add_argument("inspection", type=types.inspection_id)
    complete.add_argument("--on", type=types.day)
    complete.set_defaults(run=complete_inspection, writes=True)

    for action in ("reopen", "cancel", "remove"):
        command = inspection.add_parser(action, help=f"{action} an inspection")
        command.add_argument("inspection", type=types.inspection_id)
        command.set_defaults(run=simple_action, writes=True)

    assign = inspection.add_parser("assign", help="assign an inspection to an inspector")
    assign.add_argument("inspection", type=types.inspection_id)
    assign.add_argument("inspector", type=types.inspector_id, nargs="?")
    assign.set_defaults(run=assign_inspection, writes=True)

    report = inspection.add_parser("report", help="print an inspection report")
    report.add_argument("inspection", type=types.inspection_id)
    report.set_defaults(run=report_inspection)


def plan_inspection(fb, args) -> int:
    inspection = fb.schedule(
        args.site, args.template, asset_id=args.asset, inspector_id=args.inspector,
        scheduled=args.date,
    )
    show(args, inspection, f"Planned inspection {inspection.id} at {inspection.site_id}")
    return 0


def list_inspections(fb, args) -> int:
    inspections = fb.inspections(site_id=args.site, status=args.status,
                                 inspector_id=args.inspector)
    rows = [[i.id, i.site_id, i.asset_id or "", i.scheduled or "", i.status,
             "" if i.score is None else i.score] for i in inspections]
    text = render_table(["id", "site", "asset", "scheduled", "status", "score"], rows)
    show(args, inspections, text)
    return 0


def show_inspection(fb, args) -> int:
    inspection = fb.inspection(args.inspection)
    show(args, inspection, describe(inspection, FIELDS))
    return 0


def answer_inspection(fb, args) -> int:
    inspection = fb.answer_all(args.inspection, dict(args.answers))
    show(args, inspection, describe(inspection, ["id", "answers", "score"]))
    return 0


def complete_inspection(fb, args) -> int:
    inspection = fb.complete_inspection(args.inspection, on=args.on)
    show(args, inspection, f"Inspection {inspection.id} done on {inspection.completed_on}.")
    return 0


def simple_action(fb, args) -> int:
    if args.action == "remove":
        fb.remove_inspection(args.inspection)
        show(args, {"removed": args.inspection}, f"Removed inspection {args.inspection}.")
        return 0
    run = fb.reopen_inspection if args.action == "reopen" else fb.cancel_inspection
    inspection = run(args.inspection)
    show(args, inspection, f"Inspection {inspection.id} is {inspection.status}.")
    return 0


def assign_inspection(fb, args) -> int:
    inspection = fb.assign(args.inspection, args.inspector)
    who = inspection.inspector_id or "nobody"
    show(args, inspection, f"Inspection {inspection.id} is assigned to {who}.")
    return 0


def report_inspection(fb, args) -> int:
    text = inspection_report(fb, args.inspection)
    show(args, {"report": text}, text)
    return 0
