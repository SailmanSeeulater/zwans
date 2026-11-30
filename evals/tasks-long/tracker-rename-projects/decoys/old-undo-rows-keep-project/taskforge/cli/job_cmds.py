"""taskforge mail, digest, stale."""

from pathlib import Path

from taskforge.cli.output import add_workspace_option, emit_json, say
from taskforge.jobs.digest import send_digests
from taskforge.jobs.stale import render_stale, stale_issues
from taskforge.text import plural


def register(commands) -> None:
    mail = commands.add_parser("mail", help="queued notification mails")
    mail.add_argument("--all", action="store_true", help="include mails already sent")
    mail.add_argument("--send", type=Path, metavar="DIR", help="write them out as .eml files")
    mail.set_defaults(handler=show_mail)

    commands.add_parser("digest", help="queue the daily digests").set_defaults(
        handler=do_digest
    )

    stale = commands.add_parser("stale", help="open issues nobody touched for a while")
    stale.add_argument("--days", type=int)
    add_workspace_option(stale)
    stale.set_defaults(handler=show_stale)


def show_mail(tracker, args) -> bool:
    if args.send:
        sent = tracker.mailer.send_to_folder(args.send)
        say(f"Sent {plural(sent, 'mail')} to {args.send}")
        return bool(sent)
    mails = tracker.mail(unsent_only=not args.all)
    if args.json:
        emit_json([m.to_dict() for m in mails])
    elif mails:
        say(*(f"{m.id:<5} to {m.to:<10} {m.subject}" for m in mails))
    else:
        say("No mail.")
    return False


def do_digest(tracker, args) -> bool:
    count = send_digests(tracker)
    say(f"Queued {plural(count, 'digest')}")
    return bool(count)


def show_stale(tracker, args) -> bool:
    days = tracker.settings.stale_days if args.days is None else args.days
    key = tracker.workspace(args.workspace).key if args.workspace else None
    found = stale_issues(tracker, days, key)
    if args.json:
        emit_json([{"id": issue.id, "days": idle, "title": issue.title} for issue, idle in found])
    else:
        print(render_stale(found, days, key), end="")
    return False
