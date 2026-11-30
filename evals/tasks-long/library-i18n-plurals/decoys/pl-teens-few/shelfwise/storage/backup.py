"""Backups of the data file.

`create_backup` copies the saved data file into `backups/` next to it, named after the
file and the day (`library-2026-03-02-1.json`, then `-2`, ...). `restore_backup` checks
that a backup is a shelfwise data file (of any version this release can read), then
writes it over the data file, upgraded and with an empty undo history, and says what it
holds.
"""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from shelfwise.errors import BackupError, StoreError
from shelfwise.storage.jsonstore import TABLES, read_document, write_document
from shelfwise.storage.migrations import FORMAT_VERSION, upgrade


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    members: int
    titles: int
    copies: int
    open_loans: int


def backup_dir(data_path: Path) -> Path:
    return data_path.parent / "backups"


def create_backup(data_path: Path, today: date) -> Path:
    if not data_path.exists():
        raise BackupError("error.nothing_to_back_up", path=data_path)
    folder = backup_dir(data_path)
    folder.mkdir(parents=True, exist_ok=True)
    number = 1
    while True:
        target = folder / f"{data_path.stem}-{today.isoformat()}-{number}.json"
        if not target.exists():
            break
        number += 1
    target.write_bytes(data_path.read_bytes())
    return target


def list_backups(data_path: Path) -> list[Path]:
    folder = backup_dir(data_path)
    if not folder.is_dir():
        return []
    return sorted(folder.glob(f"{data_path.stem}-*.json"))


def describe(path: Path, document: dict) -> BackupInfo:
    tables = document.get("tables", {})
    loans = tables.get("loans", {}).values()
    return BackupInfo(
        path=path,
        members=len(tables.get("members", {})),
        titles=len(tables.get("titles", {})),
        copies=len(tables.get("copies", {})),
        open_loans=sum(1 for loan in loans if not loan.get("returned_on")),
    )


def read_backup(path: Path) -> BackupInfo:
    try:
        document = upgrade(read_document(path))
    except StoreError as exc:
        raise BackupError("error.backup_unreadable", file=path.name, reason=exc) from None
    return describe(path, document)


def restore_backup(data_path: Path, backup: Path) -> BackupInfo:
    if not backup.is_file():
        raise BackupError("error.no_backup", path=backup)
    try:
        document = upgrade(read_document(backup))
    except StoreError as exc:
        raise BackupError("error.backup_unreadable", file=backup.name, reason=exc) from None
    tables = document.get("tables", {})
    restored = {
        "format": "shelfwise",
        "version": FORMAT_VERSION,
        "tables": {name: tables.get(name, {}) for name in TABLES},
        "history": [],
    }
    write_document(data_path, restored)
    return describe(backup, restored)
