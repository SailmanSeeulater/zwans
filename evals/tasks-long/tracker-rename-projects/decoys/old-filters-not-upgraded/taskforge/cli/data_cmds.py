"""taskforge import, export, backup, backups, restore, undo, history, check."""

import json
import sys
from pathlib import Path

from taskforge.cli.output import add_workspace_option, emit_json, say
from taskforge.io.changelog import changelog
from taskforge.io.csv_export import csv_text
from taskforge.io.csv_import import import_csv
from taskforge.io.json_export import export_workspace
from taskforge.jobs.checks import check
from taskforge.store import backup
from taskforge.text import plural


def register(commands) -> None:
    importer = commands.add_parser("import", help="import issues from CSV")
    importer.add_argument("file", type=Path)
    add_workspace_option(importer, "the workspace for rows that name none")
    importer.set_defaults(handler=do_import)

    export = commands.add_parser("export", help="export issues")
    sub = export.add_subparsers(dest="format", required=True)
    as_csv = sub.add_parser("csv")
    add_workspace_option(as_csv)
    as_csv.set_defaults(handler=export_csv)
    as_json = sub.add_parser("json", help="everything about one workspace")
    as_json.add_argument("key")
    as_json.add_argument("--out", type=Path)
    as_json.set_defaults(handler=export_json)
    notes = sub.add_parser("changelog", help="release notes for a milestone")
    notes.add_argument("milestone")
    notes.set_defaults(handler=export_changelog)

    commands.add_parser("backup", help="save a backup").set_defaults(handler=do_backup)
    commands.add_parser("backups", help="list backups").set_defaults(handler=list_backups)
    restore = commands.add_parser("restore", help="restore a backup")
    restore.add_argument("file", type=Path)
    restore.set_defaults(handler=do_restore)

    commands.add_parser("undo", help="undo the last change").set_defaults(handler=do_undo)
    commands.add_parser("history", help="what undo would undo").set_defaults(
        handler=show_history
    )
    commands.add_parser("check", help="check the data file").set_defaults(handler=do_check)


def backup_folder(tracker) -> Path:
    base = tracker.store.path.parent if tracker.store.path else Path.cwd()
    return base / "backups"


def do_import(tracker, args) -> bool:
    result = import_csv(tracker, args.file, default_workspace=args.workspace)
    say(result.summary())
    return bool(result.created or result.updated)


def export_csv(tracker, args) -> bool:
    sys.stdout.write(csv_text(tracker, args.workspace))
    return False


def export_json(tracker, args) -> bool:
    document = export_workspace(tracker, args.key)
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        say(f"Wrote {args.out}")
    else:
        sys.stdout.write(text)
    return False


def export_changelog(tracker, args) -> bool:
    sys.stdout.write(changelog(tracker, args.milestone))
    return False


def do_backup(tracker, args) -> bool:
    path = backup.create_backup(tracker.store, backup_folder(tracker), tracker.clock)
    say(f"Backed up to {path}")
    return False


def list_backups(tracker, args) -> bool:
    paths = backup.list_backups(backup_folder(tracker))
    if paths:
        say(*(backup.describe(path) for path in paths))
    else:
        say("No backups.")
    return False


def do_restore(tracker, args) -> bool:
    counts = backup.restore(args.file, tracker.store)
    tracker.rebuild_indexes()
    shown = ", ".join(f"{n} {table}" for table, n in counts.items() if n) or "nothing"
    say(f"Restored {args.file.name}: {shown}")
    return True


def do_undo(tracker, args) -> bool:
    say(f"Undid {tracker.undo()}")
    return True


def show_history(tracker, args) -> bool:
    entries = tracker.history()
    if args.json:
        emit_json(entries)
    elif entries:
        for entry in entries:
            say(f"{entry['at']}  {entry['label']}  ({plural(entry['changes'], 'row')})")
    else:
        say("Nothing to undo.")
    return False


def do_check(tracker, args) -> bool:
    problems = check(tracker)
    say(*problems) if problems else say("No problems.")
    return False
