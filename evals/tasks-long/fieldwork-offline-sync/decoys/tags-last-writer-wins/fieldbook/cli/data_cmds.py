"""Tags, search, import and export, undo, backups, syncing, checks and settings."""

from pathlib import Path

from fieldbook.book import Fieldbook

from fieldbook.cli import args as types
from fieldbook.cli.output import show
from fieldbook.errors import StoreError
from fieldbook.io import calendar, csv_export, csv_import, json_export
from fieldbook.jobs.integrity import figure_problems, reference_problems
from fieldbook.jobs.reindex import index_problems
from fieldbook.reports.tables import render_table
from fieldbook.store.backup import create_backup, list_backups, restore_backup
from fieldbook.sync import sync


def register(commands) -> None:
    for name, run in (("tag", run_tag), ("untag", run_untag)):
        command = commands.add_parser(name, help=f"{name} a site, asset or finding")
        command.add_argument("record", type=types.any_id)
        command.add_argument("tags", nargs="+")
        command.set_defaults(run=run, writes=True)
    tagged = commands.add_parser("tagged", help="what has a tag")
    tagged.add_argument("tag")
    tagged.set_defaults(run=run_tagged)
    retag = commands.add_parser("retag", help="add and remove tags on many records")
    retag.add_argument("records", nargs="+", type=types.any_id)
    retag.add_argument("--add", action="append", default=[])
    retag.add_argument("--remove", action="append", default=[])
    retag.set_defaults(run=run_retag, writes=True)

    search = commands.add_parser("search", help="search sites, assets and findings")
    search.add_argument("words", nargs="+")
    search.set_defaults(run=run_search)

    imports = commands.add_parser("import", help="import sites or assets from CSV")
    imports.add_argument("kind", choices=["sites", "assets"])
    imports.add_argument("file", type=Path)
    imports.set_defaults(run=run_import, writes=True)

    export = commands.add_parser("export", help="export CSV or a site as JSON")
    export.add_argument("kind", choices=["sites", "assets", "findings", "site", "calendar"])
    export.add_argument("site", nargs="?", type=types.site_id)
    export.add_argument("--out", type=Path)
    export.set_defaults(run=run_export)

    commands.add_parser("undo", help="undo the last change").set_defaults(
        run=run_undo, writes=True
    )
    commands.add_parser("history", help="what undo would undo").set_defaults(run=run_history)

    commands.add_parser("backup", help="back up the data file").set_defaults(run=run_backup)
    commands.add_parser("backups", help="list backups").set_defaults(run=run_backups)
    restore = commands.add_parser("restore", help="bring a backup back, as a new replica")
    restore.add_argument("file", type=Path)
    restore.add_argument("--as", dest="replica_name", required=True, type=types.replica_name,
                         metavar="NAME")
    restore.set_defaults(run=run_restore, standalone=True)

    syncing = commands.add_parser("sync", help="sync with another replica's data file")
    syncing.add_argument("other", type=Path)
    syncing.set_defaults(run=run_sync, writes=True)
    clone = commands.add_parser("clone", help="copy the data file as a new replica")
    clone.add_argument("file", type=Path)
    clone.add_argument("name", type=types.replica_name)
    clone.set_defaults(run=run_clone, writes=True)
    commands.add_parser("replica", help="this file's replica id and counter").set_defaults(
        run=run_replica
    )

    commands.add_parser("check", help="check references, figures and indexes").set_defaults(
        run=run_check
    )

    settings = commands.add_parser("settings", help="show or change this tablet's settings")
    settings.add_argument("key", nargs="?")
    settings.add_argument("value", nargs="?")
    settings.set_defaults(run=run_settings, writes=True)


def run_tag(fb, args) -> int:
    tags = fb.tag(args.record, *args.tags)
    show(args, {"id": args.record, "tags": tags}, f"{args.record}: {', '.join(tags)}")
    return 0


def run_untag(fb, args) -> int:
    tags = fb.untag(args.record, *args.tags)
    show(args, {"id": args.record, "tags": tags}, f"{args.record}: {', '.join(tags) or '-'}")
    return 0


def run_tagged(fb, args) -> int:
    found = fb.tagged(args.tag)
    show(args, found, "\n".join(found) or "Nothing.")
    return 0


def run_retag(fb, args) -> int:
    changed = fb.retag(args.records, add=args.add, remove=args.remove)
    show(args, {"changed": changed}, f"Changed {len(changed)} record(s).")
    return 0


def run_search(fb, args) -> int:
    hits = fb.search(" ".join(args.words))
    rows = [[hit.kind, hit.id, hit.label] for hit in hits]
    show(args, hits, render_table(["kind", "id", "name"], rows) if hits else "Nothing found.")
    return 0


def run_import(fb, args) -> int:
    result = csv_import.import_file(fb, args.file, args.kind)
    text = (f"Created {len(result.created)}, updated {len(result.updated)}, "
            f"unchanged {len(result.unchanged)}.")
    show(args, result, text)
    return 0


def run_export(fb, args) -> int:
    if args.kind == "site":
        if args.site is None:
            raise SystemExit("export site needs a site id")
        text = json_export.export_site(fb, args.site)
    elif args.kind == "calendar":
        text = calendar.calendar_text(fb)
    else:
        text = {"sites": csv_export.sites_csv, "assets": csv_export.assets_csv,
                "findings": csv_export.findings_csv}[args.kind](fb)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"Wrote {args.out}")
    else:
        print(text, end="")
    return 0


def run_undo(fb, args) -> int:
    label = fb.undo()
    show(args, {"undone": label}, f"Undid {label}.")
    return 0


def run_history(fb, args) -> int:
    entries = fb.history()
    rows = [[entry["at"], entry["label"], entry["changes"]] for entry in entries]
    show(args, entries, render_table(["at", "what", "records"], rows) if rows else "Nothing.")
    return 0


def run_backup(fb, args) -> int:
    path = create_backup(fb.store, fb.clock)
    show(args, {"backup": str(path)}, f"Backed up to {path}")
    return 0


def run_backups(fb, args) -> int:
    paths = [str(path) for path in list_backups(fb.path)] if fb.path else []
    show(args, paths, "\n".join(paths) or "No backups.")
    return 0


def run_restore(args) -> int:
    target = types.data_path(args)
    store = restore_backup(args.file, target, args.replica_name)
    counts = {table: len(rows) for table, rows in store.tables.items()}
    show(args, {"restored": str(args.file), "counts": counts}, f"Restored {args.file}.")
    return 0


def run_sync(fb, args) -> int:
    if not args.other.exists():
        raise StoreError(f"No data file {args.other}.")
    other = Fieldbook.open(args.other, clock=fb.clock)
    here, there = sync(fb, other)
    other.save()
    show(args, {"changed_here": here, "changed_there": there},
         f"Synced with {other.replica}: {here} record(s) changed here, {there} there.")
    return 0


def run_clone(fb, args) -> int:
    clone = fb.clone(args.file, args.name)
    show(args, {"file": str(clone.path), "replica": clone.replica},
         f"Wrote {clone.path} as replica {clone.replica}.")
    return 0


def run_replica(fb, args) -> int:
    show(args, {"replica": fb.replica, "counter": fb.counter},
         f"replica: {fb.replica}\ncounter: {fb.counter}")
    return 0


def run_check(fb, args) -> int:
    problems = reference_problems(fb.store) + figure_problems(fb.store) + index_problems(fb)
    show(args, {"problems": problems}, "\n".join(problems) or "All good.")
    return 1 if problems else 0


def run_settings(fb, args) -> int:
    if args.key is not None and args.value is not None:
        fb.set_setting(args.key, None if args.value == "-" else args.value)
    if args.key is not None:
        value = fb.setting(args.key)
        show(args, {args.key: value}, f"{args.key}: {'' if value is None else value}")
        return 0
    values = fb.preferences.all()
    show(args, values, "\n".join(f"{k}: {'' if v is None else v}" for k, v in values.items()))
    return 0
