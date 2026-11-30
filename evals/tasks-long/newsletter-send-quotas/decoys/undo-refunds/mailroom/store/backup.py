"""Backups: a copy of the whole data file, with a little header, in a folder of their own.

    {"backup": {"created_at": "...", "source": "mailroom.json", "counts": {...}},
     "document": {...the data file...}}

Restoring checks every row before anything is replaced, so a damaged backup never
clobbers good data. A restored file starts with an empty undo history.
"""

import json
from pathlib import Path

from mailroom.clock import Clock
from mailroom.errors import StoreError
from mailroom.store.jsonstore import Store, read_document, write_document
from mailroom.store.migrations import FORMAT_VERSION, upgrade

REQUIRED = {
    "accounts": ("id", "name", "plan"),
    "keys": ("id", "account_id", "token"),
    "lists": ("id", "account_id", "name"),
    "subscribers": ("id", "account_id", "list_id", "email", "status"),
    "segments": ("id", "list_id", "rules"),
    "templates": ("id", "account_id", "subject", "body"),
    "campaigns": ("id", "account_id", "list_id", "status"),
    "autoresponders": ("id", "list_id", "template_id"),
    "queue": ("id", "autoresponder_id", "subscriber_id", "due_at"),
    "outbox": ("id", "account_id", "kind", "to", "queued_at"),
    "notices": ("id", "account_id", "kind"),
    "usage": ("id", "account_id", "month", "messages"),
}


def backup_name(stamp: str) -> str:
    return "mailroom-" + stamp.replace(":", "").replace("-", "") + ".json"


def create_backup(store: Store, folder: Path, clock: Clock) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    stamp = clock()
    document = store.document()
    header = {
        "created_at": stamp,
        "source": str(store.path) if store.path else None,
        "counts": {name: len(rows) for name, rows in document["tables"].items()},
    }
    target = folder / backup_name(stamp)
    number = 1
    while target.exists():
        number += 1
        target = folder / backup_name(stamp).replace(".json", f"-{number}.json")
    write_document(target, {"backup": header, "document": document})
    return target


def list_backups(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(folder.glob("mailroom-*.json"))


def read_backup(path: Path) -> dict:
    wrapper = read_document(path)
    if "document" not in wrapper or "backup" not in wrapper:
        raise StoreError(f"{path} is not a mailroom backup.")
    document = upgrade(wrapper["document"])
    tables = document.get("tables", {})
    checked = {}
    for name, required in REQUIRED.items():
        rows = tables.get(name, {})
        for key, row in rows.items():
            missing = [field for field in required if field not in row]
            if missing:
                raise StoreError(f"{path}: {name} row {key!r} has no {', '.join(missing)}.")
            if row["id"] != key:
                raise StoreError(f"{path}: {name} row {key!r} has id {row['id']!r}.")
        checked[name] = rows
    return {"format": "mailroom", "version": FORMAT_VERSION, "tables": checked, "undo": []}


def restore(path: Path, store: Store) -> dict[str, int]:
    document = read_backup(path)
    store.load_document(document)
    return {name: len(rows) for name, rows in document["tables"].items()}


def describe(path: Path) -> str:
    header = read_document(path).get("backup", {})
    counts = ", ".join(f"{n} {name}" for name, n in header.get("counts", {}).items() if n)
    return f"{path.name}  {header.get('created_at', '?')}  {counts or 'empty'}"


def dump(path: Path) -> str:
    return json.dumps(read_backup(path), indent=1, ensure_ascii=False)
