"""Backups: a copy of the whole data file, with a little header, in a folder of their own.

    {"backup": {"created_at": "...", "source": "tracker.json", "version": 3,
                "counts": {"workspaces": 2, "issues": 14, ...}},
     "document": {...the data file...}}

Restoring checks every row before anything is replaced, so a damaged backup never
clobbers good data. A restored file starts with an empty undo history.
"""

from pathlib import Path

from taskforge.clock import Clock
from taskforge.errors import StoreError
from taskforge.store.jsonstore import Store, read_document, write_document
from taskforge.store.migrations import FORMAT_VERSION, upgrade

REQUIRED = {
    "workspaces": ("id", "name"),
    "issues": ("id", "workspace", "title", "status"),
    "comments": ("id", "issue_id", "body"),
    "milestones": ("id", "workspace", "name"),
    "filters": ("id", "name", "query"),
    "subscriptions": ("id", "url"),
    "outbox": ("id", "subscription_id", "event"),
    "mail": ("id", "to", "subject"),
}


def backup_name(stamp: str) -> str:
    return "taskforge-" + stamp.replace(":", "").replace("-", "") + ".json"


def create_backup(store: Store, folder: Path, clock: Clock) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    stamp = clock()
    document = store.document()
    header = {
        "created_at": stamp,
        "source": str(store.path) if store.path else None,
        "version": FORMAT_VERSION,
        "counts": {name: len(rows) for name, rows in document["tables"].items()},
    }
    target = folder / backup_name(stamp)
    write_document(target, {"backup": header, "document": document})
    return target


def list_backups(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(folder.glob("taskforge-*.json"))


def read_backup(path: Path) -> dict:
    wrapper = read_document(path)
    if "document" not in wrapper or "backup" not in wrapper:
        raise StoreError(f"{path} is not a taskforge backup.")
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
    return {"format": "taskforge", "version": FORMAT_VERSION, "tables": checked, "undo": []}


def restore(path: Path, store: Store) -> dict[str, int]:
    document = read_backup(path)
    store.load_document(document)
    return {name: len(rows) for name, rows in document["tables"].items()}


def describe(path: Path) -> str:
    """One line per backup for `taskforge backups`: name, time and what's in it."""
    header = read_document(path).get("backup", {})
    counts = ", ".join(
        f"{n} {'workspaces' if name == 'projects' else name}"
        for name, n in header.get("counts", {}).items()
        if n
    )
    return f"{path.name}  {header.get('created_at', '?')}  {counts or 'empty'}"
