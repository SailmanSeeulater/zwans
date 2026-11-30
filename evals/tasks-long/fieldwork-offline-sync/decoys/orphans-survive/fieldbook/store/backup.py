"""Backups: a copy of the data in `backups/` next to the data file.

A backup is a data file of its own with a "backup" section saying when it was made and how
many rows each table had, so a restore can tell a truncated copy from a good one. It keeps
what syncing needs (replica id, counter, stamps, tombstones); the undo history is not
kept. A restored file is a new replica: it needs a replica id of its own, so that its
changes from then on can't be mistaken for the ones the backed-up replica went on to make.
"""

import json
from pathlib import Path

from fieldbook.clock import Clock
from fieldbook.errors import StoreError, SyncError
from fieldbook.replica import check_replica
from fieldbook.store.jsonstore import Store, read_document, write_document
from fieldbook.store.migrations import FORMAT_VERSION, upgrade

REQUIRED = ("sites", "assets", "templates", "inspections", "findings", "photos", "inspectors")


def backup_folder(data_file: Path) -> Path:
    return data_file.parent / "backups"


def create_backup(store: Store, clock: Clock, folder: Path | None = None) -> Path:
    if store.path is None and folder is None:
        raise StoreError("Nowhere to put the backup: this data has no file.")
    target_folder = folder or backup_folder(store.path)
    target_folder.mkdir(parents=True, exist_ok=True)
    made_at = clock()
    stem = store.path.stem if store.path else "fieldbook"
    name = f"{stem}-{made_at.replace(':', '').replace('-', '')}.json"
    target = target_folder / name
    counter = 1
    while target.exists():
        counter += 1
        target = target_folder / f"{name[:-5]}-{counter}.json"
    state = store.sync_state()
    document = {
        "format": "fieldbook",
        "version": FORMAT_VERSION,
        **state,
        "tables": {table: state["tables"][table] for table in REQUIRED},
        "settings": store.settings,
        "backup": {
            "made_at": made_at,
            "counts": {table: len(store.tables[table]) for table in REQUIRED},
        },
    }
    write_document(target, json.loads(json.dumps(document)))
    return target


def read_backup(path: Path, replica: str | None = None) -> dict:
    """The backup at `path` as a current document; an old one becomes replica `replica`."""
    document = read_document(path)
    info = document.get("backup")
    if not isinstance(info, dict):
        raise StoreError(f"{path} is not a fieldbook backup.")
    data = upgrade(document, replica or "main")
    counts = info.get("counts", {})
    for table in REQUIRED:
        expected = counts.get(table)
        actual = len(data.get("tables", {}).get(table, {}))
        if expected is not None and expected != actual:
            raise StoreError(
                f"{path} is damaged: {table} should have {expected} rows, it has {actual}."
            )
    return data


def restore_backup(path: Path, target: Path, replica: str) -> Store:
    """Replace the data file `target` with the backup at `path`, as replica `replica`."""
    check_replica(replica)
    original = read_document(path).get("replica")
    if original is not None and original == replica:
        raise SyncError(f"The backup is replica {original}; restore it under another id.")
    data = read_backup(path, replica)
    store = Store(target, replica)
    store.load_document({**data, "replica": replica, "undo": []})
    store.save()
    return store


def list_backups(data_file: Path) -> list[Path]:
    folder = backup_folder(data_file)
    if not folder.is_dir():
        return []
    return sorted(folder.glob(f"{data_file.stem}-*.json"))
