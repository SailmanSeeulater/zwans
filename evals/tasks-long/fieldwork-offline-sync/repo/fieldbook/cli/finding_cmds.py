"""`fieldbook finding ...` and `fieldbook photo ...`"""

from fieldbook.cli import args as types
from fieldbook.cli.output import describe, show
from fieldbook.models import SEVERITIES
from fieldbook.reports.tables import render_table

FIELDS = ["id", "inspection_id", "site_id", "asset_id", "title", "severity", "status", "due",
          "closed_on", "tags", "notes"]


def register(commands) -> None:
    finding = commands.add_parser("finding", help="findings").add_subparsers(
        dest="action", required=True, metavar="ACTION"
    )

    add = finding.add_parser("add", help="record a finding")
    add.add_argument("inspection", type=types.inspection_id)
    add.add_argument("title")
    add.add_argument("--severity", choices=SEVERITIES, default="medium")
    add.add_argument("--due", type=types.day)
    add.add_argument("--tag", action="append", default=[])
    add.add_argument("--notes", default="")
    add.set_defaults(run=add_finding, writes=True)

    listing = finding.add_parser("list", help="list findings")
    listing.add_argument("--site", type=types.site_id)
    listing.add_argument("--severity", choices=SEVERITIES)
    state = listing.add_mutually_exclusive_group()
    state.add_argument("--open", action="store_true")
    state.add_argument("--closed", action="store_true")
    listing.set_defaults(run=list_findings)

    view = finding.add_parser("show", help="show a finding")
    view.add_argument("finding", type=types.finding_id)
    view.set_defaults(run=show_finding)

    edit = finding.add_parser("edit", help="change a finding")
    edit.add_argument("finding", type=types.finding_id)
    edit.add_argument("--title")
    edit.add_argument("--severity", choices=SEVERITIES)
    edit.add_argument("--due", type=types.day)
    edit.add_argument("--notes")
    edit.set_defaults(run=edit_finding, writes=True)

    close = finding.add_parser("close", help="close a finding")
    close.add_argument("finding", type=types.finding_id)
    close.add_argument("--on", type=types.day)
    close.set_defaults(run=close_finding, writes=True)

    close_all = finding.add_parser("close-all", help="close every open finding that matches")
    close_all.add_argument("--site", type=types.site_id)
    close_all.add_argument("--severity", choices=SEVERITIES)
    close_all.add_argument("--on", type=types.day)
    close_all.set_defaults(run=close_all_findings, writes=True)

    for action in ("reopen", "remove"):
        command = finding.add_parser(action, help=f"{action} a finding")
        command.add_argument("finding", type=types.finding_id)
        command.set_defaults(run=simple_action, writes=True)

    photo = commands.add_parser("photo", help="photos of findings").add_subparsers(
        dest="action", required=True, metavar="ACTION"
    )
    add = photo.add_parser("add", help="record a photo")
    add.add_argument("finding", type=types.finding_id)
    add.add_argument("filename")
    add.add_argument("--caption", default="")
    add.add_argument("--size", type=int, default=0)
    add.set_defaults(run=add_photo, writes=True)
    listing = photo.add_parser("list", help="list a finding's photos")
    listing.add_argument("finding", type=types.finding_id)
    listing.set_defaults(run=list_photos)
    remove = photo.add_parser("remove", help="forget a photo")
    remove.add_argument("photo", type=types.photo_id)
    remove.set_defaults(run=remove_photo, writes=True)


def add_finding(fb, args) -> int:
    finding = fb.add_finding(args.inspection, args.title, severity=args.severity, due=args.due,
                             tags=args.tag, notes=args.notes)
    show(args, finding, f"Recorded finding {finding.id}: {finding.title}")
    return 0


def list_findings(fb, args) -> int:
    status = "open" if args.open else "closed" if args.closed else None
    findings = fb.findings(site_id=args.site, status=status, severity=args.severity)
    rows = [[f.id, f.site_id, f.severity, f.status, f.due or "", f.title] for f in findings]
    show(args, findings, render_table(["id", "site", "severity", "status", "due", "title"],
                                      rows))
    return 0


def show_finding(fb, args) -> int:
    finding = fb.finding(args.finding)
    text = describe(finding, FIELDS)
    photos = fb.photos(finding.id)
    if photos:
        text += "\nphotos: " + ", ".join(p.filename for p in photos)
    show(args, finding, text)
    return 0


def edit_finding(fb, args) -> int:
    finding = fb.update_finding(args.finding, title=args.title, severity=args.severity,
                                due=args.due, notes=args.notes)
    show(args, finding, describe(finding, FIELDS))
    return 0


def close_finding(fb, args) -> int:
    finding = fb.close_finding(args.finding, on=args.on)
    show(args, finding, f"Closed finding {finding.id} on {finding.closed_on}.")
    return 0


def close_all_findings(fb, args) -> int:
    closed = fb.close_findings(site_id=args.site, severity=args.severity, on=args.on)
    show(args, {"closed": closed}, f"Closed {len(closed)} finding(s).")
    return 0


def simple_action(fb, args) -> int:
    if args.action == "remove":
        fb.remove_finding(args.finding)
        show(args, {"removed": args.finding}, f"Removed finding {args.finding}.")
        return 0
    finding = fb.reopen_finding(args.finding)
    show(args, finding, f"Finding {finding.id} is open again.")
    return 0


def add_photo(fb, args) -> int:
    photo = fb.attach_photo(args.finding, args.filename, caption=args.caption,
                            size_bytes=args.size)
    show(args, photo, f"Recorded photo {photo.id}: {photo.filename}")
    return 0


def list_photos(fb, args) -> int:
    photos = fb.photos(args.finding)
    rows = [[p.id, p.filename, p.caption, p.size_bytes] for p in photos]
    show(args, photos, render_table(["id", "file", "caption", "bytes"], rows))
    return 0


def remove_photo(fb, args) -> int:
    fb.remove_photo(args.photo)
    show(args, {"removed": args.photo}, f"Removed photo {args.photo}.")
    return 0
