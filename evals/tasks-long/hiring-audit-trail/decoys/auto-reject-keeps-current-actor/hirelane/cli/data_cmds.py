"""Import and export, the audit trail, backups, undo, and the scheduled jobs."""

from pathlib import Path

from hirelane.audit import audit_line
from hirelane.cli.output import emit_json, say
from hirelane.clock import check_time
from hirelane.io.audit_export import audit_csv
from hirelane.io.csv_export import candidates_csv
from hirelane.io.csv_import import import_candidates
from hirelane.io.json_export import candidate_document, candidate_json
from hirelane.io.packet import candidate_packet
from hirelane.jobs import deliver, run_auto_reject, run_reminders
from hirelane.jobs.deliver import file_sender
from hirelane.store import backup


def register(commands) -> None:
    importing = commands.add_parser("import", help="import candidates from CSV")
    importing.add_argument("file", type=Path)
    importing.set_defaults(handler=import_file)

    export = commands.add_parser("export", help="export data")
    kinds = export.add_subparsers(dest="export_kind", required=True, metavar="KIND")
    csv_export = kinds.add_parser("csv", help="all candidates as CSV")
    csv_export.add_argument("--out", type=Path)
    csv_export.set_defaults(handler=export_csv)
    one = kinds.add_parser("candidate", help="everything about one candidate, as JSON")
    one.add_argument("candidate_id")
    one.add_argument("--out", type=Path)
    one.set_defaults(handler=export_candidate)
    packet = kinds.add_parser("packet", help="a text packet for the hiring panel")
    packet.add_argument("candidate_id")
    packet.add_argument("--out", type=Path)
    packet.set_defaults(handler=export_packet)
    trail = kinds.add_parser("audit", help="the whole audit trail as CSV")
    trail.add_argument("--out", type=Path)
    trail.set_defaults(handler=export_audit)

    audit = commands.add_parser("audit", help="who changed what")
    audit.add_argument("--record")
    audit.add_argument("--candidate")
    audit.add_argument("--actor")
    audit.add_argument("--action")
    audit.add_argument("--since")
    audit.set_defaults(handler=show_audit)

    commands.add_parser("backup", help="save a backup").set_defaults(handler=make_backup)
    commands.add_parser("backups", help="list backups").set_defaults(handler=list_backups)
    restore = commands.add_parser("restore", help="bring back a backup")
    restore.add_argument("file", type=Path)
    restore.set_defaults(handler=restore_backup)

    commands.add_parser("undo", help="undo the last change").set_defaults(handler=undo)
    commands.add_parser("history", help="what undo would undo").set_defaults(handler=history)

    commands.add_parser("auto-reject", help="reject stale applications").set_defaults(
        handler=auto_reject
    )
    commands.add_parser("remind", help="queue interview reminders").set_defaults(
        handler=remind
    )
    commands.add_parser("deliver", help="send the outbox").set_defaults(handler=send_outbox)
    outbox = commands.add_parser("outbox", help="list messages in the outbox")
    outbox.add_argument("--status", choices=("queued", "sent", "failed"))
    outbox.set_defaults(handler=show_outbox)


def _write(text: str, out: Path | None) -> None:
    if out is None:
        print(text, end="")
    else:
        out.write_text(text, encoding="utf-8")
        say(f"Wrote {out}")


def import_file(hl, args) -> bool:
    result = import_candidates(hl, args.file)
    say(f"Imported {args.file.name}: {result.summary()}")
    return True


def export_csv(hl, args) -> bool:
    _write(candidates_csv(hl), args.out)
    return False


def export_candidate(hl, args) -> bool:
    if args.out is None and args.json:
        emit_json(candidate_document(hl, args.candidate_id))
    else:
        _write(candidate_json(hl, args.candidate_id), args.out)
    return False


def export_packet(hl, args) -> bool:
    _write(candidate_packet(hl, args.candidate_id), args.out)
    return False


def export_audit(hl, args) -> bool:
    _write(audit_csv(hl), args.out)
    return False


def show_audit(hl, args) -> bool:
    since = check_time(args.since) if args.since else None
    entries = hl.audit(
        record=args.record,
        candidate=args.candidate,
        actor=args.actor,
        action=args.action,
        since=since,
    )
    if args.json:
        emit_json([entry.to_dict() for entry in entries])
    else:
        say(*(audit_line(entry) for entry in entries))
    return False


def _backup_folder(hl) -> Path:
    base = hl.store.path.parent if hl.store.path else Path.cwd()
    return base / "backups"


def make_backup(hl, args) -> bool:
    target = backup.create_backup(hl.store, _backup_folder(hl), hl.clock)
    say(f"Saved {target}")
    return False


def list_backups(hl, args) -> bool:
    say(*(backup.describe(path) for path in backup.list_backups(_backup_folder(hl))))
    return False


def restore_backup(hl, args) -> bool:
    counts = backup.restore(args.file, hl.store)
    hl.rebuild_indexes()
    say("Restored " + ", ".join(f"{n} {name}" for name, n in counts.items() if n))
    return True


def undo(hl, args) -> bool:
    say(f"Undid {hl.undo()}")
    return True


def history(hl, args) -> bool:
    entries = hl.history()
    if args.json:
        emit_json(entries)
    else:
        say(*(f"{e['at']}  {e['actor']}  {e['label']}  ({e['changes']} rows)" for e in entries))
    return False


def auto_reject(hl, args) -> bool:
    rejected = run_auto_reject(hl)
    listed = f": {', '.join(rejected)}" if rejected else ""
    say(f"Rejected {len(rejected)} stale applications{listed}")
    return bool(rejected)


def remind(hl, args) -> bool:
    reminded = run_reminders(hl)
    say(f"Queued {len(reminded)} reminders")
    return bool(reminded)


def send_outbox(hl, args) -> bool:
    base = hl.store.path.parent if hl.store.path else Path.cwd()
    counts = deliver(hl, file_sender(base / "outbox.log"))
    say(f"Sent {counts['sent']}, retrying {counts['retry']}, failed {counts['failed']}")
    return any(counts.values())


def show_outbox(hl, args) -> bool:
    messages = hl.outbox(args.status)
    if args.json:
        emit_json([message.to_dict() for message in messages])
    else:
        say(*(f"{m.id:<5} {m.status:<7} {m.template:<10} {m.to}" for m in messages))
    return False
