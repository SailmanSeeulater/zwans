"""Backups: a copy of the data file, with a little header, in a folder of their own.

    {"backup": {"created_at": "...", "source": "hirelane.json", "counts": {"jobs": 3, ...}},
     "document": {...the data file...}}

Restoring checks every row before anything is replaced, so a damaged backup never
clobbers good data. A restored file starts with an empty undo history and the backup's
audit trail.
"""

from pathlib import Path

from hirelane.clock import Clock
from hirelane.errors import StoreError
from hirelane.store.jsonstore import Store, read_document, write_document
from hirelane.store.migrations import FORMAT_VERSION, upgrade

REQUIRED = {
    "jobs": ("id", "title", "status"),
    "candidates": ("id", "name"),
    "applications": ("id", "candidate_id", "job_id", "stage"),
    "interviews": ("id", "application_id", "interviewer", "at"),
    "scorecards": ("id", "interview_id", "rating"),
    "offers": ("id", "application_id", "salary"),
    "notes": ("id", "candidate_id", "text"),
    "referrals": ("id", "candidate_id", "referrer"),
    "outbox": ("id", "to", "template"),
}


def backup_name(stamp: str) -> str:
    return "hirelane-" + stamp.replace(":", "").replace("-", "") + ".json"


def create_backup(store: Store, folder: Path, clock: Clock) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    stamp = clock()
    document = store.document()
    header = {
        "created_at": stamp,
        "source": store.path.name if store.path else None,
        "counts": {name: len(rows) for name, rows in document["tables"].items()},
    }
    target = folder / backup_name(stamp)
    write_document(target, {"backup": header, "document": document})
    return target


def list_backups(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(folder.glob("hirelane-*.json"))


def read_backup(path: Path) -> dict:
    wrapper = read_document(path)
    if "document" not in wrapper or "backup" not in wrapper:
        raise StoreError(f"{path} is not a hirelane backup.")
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
    trail = document.get("audit", [])
    if not isinstance(trail, list):
        raise StoreError(f"{path}: the audit trail is not a list.")
    return {
        "format": "hirelane",
        "version": FORMAT_VERSION,
        "tables": checked,
        "undo": [],
        "audit": trail,
    }


def restore(path: Path, store: Store) -> dict[str, int]:
    document = read_backup(path)
    store.load_document(document)
    return {name: len(rows) for name, rows in document["tables"].items()}


def describe(path: Path) -> str:
    header = read_document(path).get("backup", {})
    counts = ", ".join(f"{n} {name}" for name, n in header.get("counts", {}).items() if n)
    return f"{path.name}  {header.get('created_at', '?')}  {counts or 'empty'}"
