"""Backups: copies of the data file in a `backups/` folder next to it.

A backup is the data file as it was saved, with the undo history left out. Restoring
checks the backup first (see jobs/integrity.py) and refuses one with problems, then
writes it over the data file in the current format.
"""

import json
from pathlib import Path

from fixit.clock import Clock, parse
from fixit.errors import StoreError
from fixit.store.jsonstore import TABLES, read_document, write_document
from fixit.store.migrations import FORMAT_VERSION, upgrade


def backup_folder(data_file: Path) -> Path:
    return data_file.parent / "backups"


def create_backup(document: dict, data_file: Path, clock: Clock) -> Path:
    folder = backup_folder(data_file)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = parse(clock()).strftime("%Y%m%d-%H%M%S")
    target = folder / f"{data_file.stem}-{stamp}.json"
    number = 1
    while target.exists():
        number += 1
        target = folder / f"{data_file.stem}-{stamp}-{number}.json"
    copy = dict(document)
    copy["undo"] = []
    target.write_text(json.dumps(copy, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


def list_backups(data_file: Path) -> list[Path]:
    folder = backup_folder(data_file)
    if not folder.is_dir():
        return []
    return sorted(folder.glob(f"{data_file.stem}-*.json"))


def read_backup(path: Path) -> dict:
    """The backup as a current-format document (upgraded if it is older)."""
    document = upgrade(read_document(path))
    tables = document.get("tables")
    if not isinstance(tables, dict):
        raise StoreError(f"{path} has no tables.")
    return {
        "format": "fixit",
        "version": FORMAT_VERSION,
        "tables": {name: dict(tables.get(name, {})) for name in TABLES},
        "undo": [],
    }


def restore_backup(path: Path, data_file: Path) -> dict:
    from fixit.jobs.integrity import check_document

    document = read_backup(path)
    problems = check_document(document)
    if problems:
        raise StoreError(f"{path.name} has problems: " + "; ".join(problems[:5]))
    write_document(data_file, document)
    return document
