"""mailroom import, export, run, deliver, prune, bounce, outbox, notices, undo, history,
backup, backups, restore."""

from pathlib import Path

from mailroom.api.views import message_view
from mailroom.cli.output import account_id, emit_json, message_line, plural, say
from mailroom.io.csv_export import csv_text
from mailroom.io.csv_import import import_csv
from mailroom.io.json_export import json_text, list_document
from mailroom.jobs import deliver, prune, run_jobs
from mailroom.store import backup


def register(commands) -> None:
    imp = commands.add_parser("import", help="import subscribers from CSV")
    imp.add_argument("list")
    imp.add_argument("file", type=Path)
    imp.set_defaults(handler=import_file)

    exp = commands.add_parser("export", help="export a list's subscribers")
    exp.add_argument("list")
    exp.add_argument("--format", choices=("csv", "json"), default="csv")
    exp.set_defaults(handler=export_list)

    commands.add_parser("run", help="send due campaigns and autoresponders").set_defaults(
        handler=run
    )
    commands.add_parser("deliver", help="hand queued messages to the transport").set_defaults(
        handler=deliver_outbox
    )
    pr = commands.add_parser("prune", help="delete old delivered and bounced messages")
    pr.add_argument("--days", type=int, default=90)
    pr.set_defaults(handler=prune_outbox)

    bounce = commands.add_parser("bounce", help="record a bounce")
    bounce.add_argument("email")
    bounce.add_argument("--soft", action="store_true")
    bounce.set_defaults(handler=record_bounce)

    out = commands.add_parser("outbox", help="messages in the outbox")
    out.add_argument("--status")
    out.set_defaults(handler=show_outbox)

    commands.add_parser("notices", help="the account's notices").set_defaults(handler=show_notices)
    commands.add_parser("undo", help="undo the last change").set_defaults(handler=undo)
    commands.add_parser("history", help="what undo would undo").set_defaults(handler=history)
    commands.add_parser("backup", help="save a backup next to the data file").set_defaults(
        handler=make_backup
    )
    commands.add_parser("backups", help="list backups").set_defaults(handler=list_backups)
    restore = commands.add_parser("restore", help="bring back a backup")
    restore.add_argument("file", type=Path)
    restore.set_defaults(handler=restore_backup)


def import_file(room, args) -> bool:
    result = import_csv(room, args.list, args.file)
    say(result.summary())
    for line, problem in result.skipped:
        say(f"  line {line}: {problem}")
    return True


def export_list(room, args) -> bool:
    if args.format == "json":
        print(json_text(list_document(room, args.list)), end="")
    else:
        print(csv_text(room.subscribers_of(args.list)), end="")
    return False


def run(room, args) -> bool:
    report = run_jobs(room)
    if args.json:
        emit_json(
            {
                "campaigns_sent": report.campaigns_sent,
                "autoresponders_sent": report.autoresponders_sent,
                "campaigns_held": report.campaigns_held,
                "autoresponders_waiting": report.autoresponders_waiting,
            }
        )
    else:
        say(report.summary())
    return True


def deliver_outbox(room, args) -> bool:
    report = deliver(room)
    say(f"Delivered {plural(len(report.delivered), 'message')}")
    return True


def prune_outbox(room, args) -> bool:
    removed = prune(room, args.days)
    say(f"Pruned {plural(removed, 'message')}")
    return True


def record_bounce(room, args) -> bool:
    changed = room.bounce(args.email, hard=not args.soft, account_id=account_id(room, args))
    say(f"Recorded; {plural(len(changed), 'subscriber')} affected")
    return True


def show_outbox(room, args) -> bool:
    messages = room.outbox(account_id(room, args), args.status)
    if args.json:
        emit_json([message_view(m) for m in messages])
        return False
    for message in messages:
        say(message_line(message))
    return False


def show_notices(room, args) -> bool:
    notices = room.notices_of(account_id(room, args))
    if args.json:
        emit_json([n.to_row() for n in notices])
        return False
    for notice in notices:
        details = ", ".join(f"{key}={value}" for key, value in notice.data.items())
        say(f"{notice.at}  {notice.kind}  {details}".rstrip())
    return False


def undo(room, args) -> bool:
    say(f"Undid {room.undo()}")
    return True


def history(room, args) -> bool:
    for entry in room.history():
        say(f"{entry['at']}  {entry['label']}  ({plural(entry['changes'], 'row')})")
    return False


def backup_folder(room) -> Path:
    if room.store.path is None:
        return Path("backups")
    return room.store.path.parent / "backups"


def make_backup(room, args) -> bool:
    path = backup.create_backup(room.store, backup_folder(room), room.clock)
    say(f"Saved {path}")
    return False


def list_backups(room, args) -> bool:
    for path in backup.list_backups(backup_folder(room)):
        say(backup.describe(path))
    return False


def restore_backup(room, args) -> bool:
    counts = backup.restore(args.file, room.store)
    room.rebuild_indexes()
    shown = ", ".join(f"{n} {name}" for name, n in counts.items() if n)
    say(f"Restored {args.file.name}: {shown or 'empty'}")
    return True
