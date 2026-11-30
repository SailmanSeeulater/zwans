"""mailroom report account | campaign ID | list ID."""

from mailroom.cli.output import account_id, emit_json, say
from mailroom.reports import (
    account_report,
    campaign_report,
    list_growth,
    render_account_report,
    render_campaign_report,
    render_list_growth,
)


def register(commands) -> None:
    report = commands.add_parser("report", help="reports")
    sub = report.add_subparsers(dest="kind", required=True)
    sub.add_parser("account").set_defaults(handler=report_account)
    campaign = sub.add_parser("campaign")
    campaign.add_argument("id")
    campaign.set_defaults(handler=report_campaign)
    growth = sub.add_parser("list")
    growth.add_argument("id")
    growth.set_defaults(handler=report_list)


def show(args, data: dict, render) -> bool:
    if args.json:
        emit_json(data)
    else:
        say(*render(data))
    return False


def report_account(room, args) -> bool:
    return show(args, account_report(room, account_id(room, args)), render_account_report)


def report_campaign(room, args) -> bool:
    return show(args, campaign_report(room, args.id), render_campaign_report)


def report_list(room, args) -> bool:
    return show(args, list_growth(room, args.id), render_list_growth)
