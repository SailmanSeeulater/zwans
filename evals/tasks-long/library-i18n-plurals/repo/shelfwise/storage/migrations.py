"""Upgrades of data files written by earlier releases.

Version 1 (shelfwise 0.x) kept the library's settings flat at the top of the document,
gave each copy a single `branch`, wrote loan dates as `out`/`due`/`returned`, kept a
title's subjects as one comma-separated string, and had no transfers, notices, member
status or undo history. Version 2 is the current format. Files are upgraded in memory
when they're opened and saved in the current format.
"""

import copy

from shelfwise.models import DEFAULT_NAME
from shelfwise.errors import StoreError

FORMAT_VERSION = 2


def _v1_to_v2(document: dict) -> dict:
    tables = document.get("tables", {})
    old = document.get("library", {})
    policy = {
        key: old[key]
        for key in ("loan_days", "max_renewals", "max_loans", "hold_shelf_days")
        if key in old
    }
    tables["settings"] = {
        "library": {"id": "library", "name": old.get("name", DEFAULT_NAME), "policy": policy}
    }
    for row in tables.get("titles", {}).values():
        subjects = row.get("subjects", "")
        if isinstance(subjects, str):
            row["subjects"] = sorted(
                {part.strip().lower() for part in subjects.split(",") if part.strip()}
            )
    for row in tables.get("copies", {}).values():
        row.setdefault("home_branch", row["branch"])
    for row in tables.get("members", {}).values():
        row.setdefault("status", "active")
        row.setdefault("blocked_until", None)
    for row in tables.get("loans", {}).values():
        row["out_on"] = row.pop("out")
        row["due_on"] = row.pop("due")
        row["returned_on"] = row.pop("returned", None)
        row.setdefault("renewals", 0)
        row.setdefault("due_soon_sent", False)
        row.setdefault("overdue_sent", False)
    tables.setdefault("holds", {})
    tables.setdefault("transfers", {})
    tables.setdefault("notices", {})
    return {"format": "shelfwise", "version": 2, "tables": tables, "history": []}


STEPS = {1: _v1_to_v2}


def upgrade(document: dict) -> dict:
    document = copy.deepcopy(document)
    version = document.get("version", 1)
    if not isinstance(version, int) or version < 1:
        raise StoreError(f"Unknown data file version {version!r}.")
    if version > FORMAT_VERSION:
        raise StoreError(
            f"This data file was written by a newer shelfwise (version {version})."
        )
    while version < FORMAT_VERSION:
        document = STEPS[version](document)
        version = document["version"]
    return document
