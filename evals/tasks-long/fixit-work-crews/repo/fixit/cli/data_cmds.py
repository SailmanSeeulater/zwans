"""fixit import / export / ical / search / backup / restore / check / undo / history"""

from pathlib import Path

from fixit.cli.output import emit_json, order_json, order_line, say
from fixit.io import csv_export, ical, json_export
from fixit.io.csv_import import import_orders
from fixit.jobs.integrity import check
from fixit.store.backup import create_backup, list_backups, restore_backup


def register(commands) -> None:
    importer = commands.add_parser("import", help="import work orders from CSV")
    importer.add_argument("file", type=Path)
    importer.set_defaults(handler=import_file)

    export = commands.add_parser("export", help="export work orders")
    export.add_argument("kind", choices=("csv", "json"))
    export.add_argument("--out", type=Path)
    export.set_defaults(handler=export_orders)

    feed = commands.add_parser("ical", help="a technician's visits as an iCalendar feed")
    feed.add_argument("technician")
    feed.add_argument("--out", type=Path)
    feed.set_defaults(handler=ical_feed)

    search = commands.add_parser("search", help="search work orders")
    search.add_argument("text", nargs="+")
    search.set_defaults(handler=search_orders)

    backup = commands.add_parser("backup", help="save a copy of the data file")
    backup.add_argument("--list", action="store_true")
    backup.set_defaults(handler=make_backup)

    restore = commands.add_parser("restore", help="bring back a backup")
    restore.add_argument("file", type=Path)
    restore.set_defaults(handler=restore_file)

    checker = commands.add_parser("check", help="look for inconsistencies in the data file")
    checker.set_defaults(handler=check_file)

    undo = commands.add_parser("undo", help="undo the last change")
    undo.set_defaults(handler=undo_last)

    history = commands.add_parser("history", help="what undo would undo")
    history.set_defaults(handler=show_history)


def _write(text: str, out: Path | None) -> None:
    if out is None:
        print(text, end="")
    else:
        out.write_text(text, encoding="utf-8", newline="")
        say(f"Wrote {out}")


def import_file(fx, args) -> bool:
    result = import_orders(fx, args.file)
    say(f"Imported {len(result.created)} new and {len(result.updated)} updated orders")
    return True


def export_orders(fx, args) -> bool:
    text = csv_export.csv_text(fx) if args.kind == "csv" else json_export.json_text(fx)
    _write(text, args.out)
    return False


def ical_feed(fx, args) -> bool:
    _write(ical.feed(fx, fx.technicians.find(args.technician).id), args.out)
    return False


def search_orders(fx, args) -> bool:
    orders = fx.search(" ".join(args.text))
    if args.json:
        emit_json([order_json(order) for order in orders])
    else:
        say(*(order_line(order) for order in orders))
    return False


def make_backup(fx, args) -> bool:
    if args.list:
        say(*(str(path) for path in list_backups(args.path)))
        return False
    fx.save()
    target = create_backup(fx.store.document(), args.path, fx.clock)
    say(f"Saved {target}")
    return False


def restore_file(fx, args) -> bool:
    restore_backup(args.file, args.path)
    say(f"Restored {args.file.name}")
    return False


def check_file(fx, args) -> bool:
    problems = check(fx)
    if args.json:
        emit_json(problems)
    elif problems:
        say(*problems)
    else:
        say("No problems found")
    return False


def undo_last(fx, args) -> bool:
    label = fx.undo()
    say(f"Undid: {label}")
    return True


def show_history(fx, args) -> bool:
    entries = fx.history()
    if args.json:
        emit_json(entries)
    else:
        say(*(f"{e['at']}  {e['label']}" for e in entries))
    return False
