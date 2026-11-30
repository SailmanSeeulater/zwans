"""`shelfwise import`, `export`, `backup`, `backups`, `restore`, `undo`, `history`, `stats`."""

from pathlib import Path

from shelfwise.cli.output import emit_json, say
from shelfwise.errors import BackupError, InvalidValue
from shelfwise.io.csv_export import loans_csv, members_csv, titles_csv
from shelfwise.io.csv_import import import_members, import_titles
from shelfwise.io.json_export import member_json
from shelfwise.services.history import describe
from shelfwise.storage.backup import create_backup, list_backups, restore_backup

EXPORTS = {"titles": titles_csv, "members": members_csv, "loans": loans_csv}


def register(commands) -> None:
    imp = commands.add_parser("import", help="import titles or members from CSV")
    imp.add_argument("kind", choices=["titles", "members"])
    imp.add_argument("file", type=Path)
    imp.set_defaults(handler=run_import)

    exp = commands.add_parser("export", help="export as CSV, or one member as JSON")
    exp.add_argument("kind", choices=["titles", "members", "loans", "member"])
    exp.add_argument("member", nargs="?", help="for `export member`: the member")
    exp.add_argument("--out", type=Path, help="write to a file instead of printing")
    exp.set_defaults(handler=run_export)

    backup = commands.add_parser("backup", help="save a backup of the data file")
    backup.set_defaults(handler=run_backup)
    backups = commands.add_parser("backups", help="list the backups")
    backups.set_defaults(handler=show_backups)
    restore = commands.add_parser("restore", help="bring back a backup")
    restore.add_argument("file", type=Path)
    restore.set_defaults(handler=run_restore)

    undo = commands.add_parser("undo", help="undo the last change")
    undo.set_defaults(handler=run_undo)
    history = commands.add_parser("history", help="what undo would undo")
    history.set_defaults(handler=show_history)
    stats = commands.add_parser("stats", help="how much is in the library")
    stats.set_defaults(handler=show_stats)


def run_import(library, args) -> bool:
    reader = import_titles if args.kind == "titles" else import_members
    result = reader(library, args.file)
    if args.json:
        emit_json(
            {
                "added": result.added,
                "updated": result.updated,
                "skipped": [{"line": line, "reason": why} for line, why in result.skipped],
            }
        )
        return True
    lines = [f"Added {result.added} rows.", f"Updated {result.updated} rows."]
    if result.skipped:
        lines.append(f"Skipped {len(result.skipped)} rows:")
        lines.extend(f"  line {line}: {why}" for line, why in result.skipped)
    say(*lines)
    return True


def run_export(library, args) -> bool:
    if args.kind == "member":
        if not args.member:
            raise InvalidValue("Which member? Give an id or a card number.")
        text = member_json(library, args.member)
        rows = 1
    else:
        text = EXPORTS[args.kind](library)
        rows = text.count("\n") - 1
    if args.out is None:
        print(text, end="")
        return False
    args.out.write_text(text, encoding="utf-8")
    say(f"Wrote {rows} rows to {args.out}.")
    return False


def run_backup(library, args) -> bool:
    if library.path is None:
        raise BackupError("This library isn't saved in a file.")
    library.save()
    target = create_backup(library.path, library.today())
    if args.json:
        emit_json({"backup": str(target)})
    else:
        say(f"Saved a backup to {target}.")
    return False


def show_backups(library, args) -> bool:
    found = list_backups(library.path)
    if args.json:
        emit_json([str(path) for path in found])
        return False
    if not found:
        say("No backups yet.")
    for path in found:
        say(path.name)
    return False


def run_restore(library, args) -> bool:
    info = restore_backup(library.path, args.file)
    if args.json:
        emit_json(
            {
                "backup": str(info.path),
                "members": info.members,
                "titles": info.titles,
                "copies": info.copies,
                "loans": info.open_loans,
            }
        )
        return False
    say(
        f"Restored {info.path.name}.",
        f"  {info.members} members",
        f"  {info.titles} titles",
        f"  {info.copies} copies",
        f"  {info.open_loans} items on loan",
    )
    return False


def run_undo(library, args) -> bool:
    code = library.undo()
    if args.json:
        emit_json({"undone": code})
    else:
        say(f"Undid {describe(code)}.")
    return True


def show_history(library, args) -> bool:
    entries = library.history.entries()
    if args.json:
        emit_json(entries)
        return False
    if not entries:
        say("Nothing to undo.")
    for entry in entries:
        say(f"{entry['on']}  {describe(entry['op'])}  ({entry['rows']} rows)")
    return False


def show_stats(library, args) -> bool:
    store = library.store
    counts = {
        "titles": store.count("titles"),
        "copies": len([r for r in store.rows("copies") if r["status"] not in ("lost", "withdrawn")]),
        "members": len(library.members.all()),
        "loans": len(library.loans.open_loans()),
        "holds": len([r for r in store.rows("holds") if r["status"] == "waiting"]),
    }
    if args.json:
        emit_json(counts)
        return False
    say(
        f"{counts['titles']} titles",
        f"{counts['copies']} copies",
        f"{counts['members']} members",
        f"{counts['loans']} items on loan",
        f"{counts['holds']} holds waiting",
    )
    return False
