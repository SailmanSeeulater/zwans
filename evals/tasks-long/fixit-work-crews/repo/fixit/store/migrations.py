"""Bringing data files written by older releases up to date.

Version 1 (fixit 1.x) kept each table as a list at the top level, called the assigned
technician of an order and of a visit `tech`, wrote skills as one comma-separated string
and had no undo history, notices or webhooks. Version 2 is today's format.
"""

import copy

from fixit.errors import StoreError

FORMAT_VERSION = 2

V1_TABLES = ("buildings", "units", "residents", "technicians", "vendors", "orders", "visits")


def upgrade(document: dict) -> dict:
    if document.get("format", "fixit") != "fixit":
        raise StoreError("Not a fixit data file.")
    version = document.get("version", 1)
    if not isinstance(version, int) or version < 1:
        raise StoreError(f"Unknown data file version {version!r}.")
    if version > FORMAT_VERSION:
        raise StoreError(
            f"This data file is version {version}; this fixit reads up to {FORMAT_VERSION}."
        )
    data = copy.deepcopy(document)
    if version == 1:
        data = _from_v1(data)
    return data


def _from_v1(old: dict) -> dict:
    tables: dict[str, dict] = {}
    for name in V1_TABLES:
        tables[name] = {row["id"]: dict(row) for row in old.get(name, [])}

    for row in tables["technicians"].values():
        skills = row.get("skills", "")
        if isinstance(skills, str):
            row["skills"] = [part.strip() for part in skills.split(",") if part.strip()]
        row.setdefault("hours", None)
        row.setdefault("active", True)
        row.setdefault("updated_at", row.get("created_at", ""))

    for row in tables["orders"].values():
        row["assignee"] = row.pop("tech", None) or None
        row.setdefault("description", "")
        row.setdefault("resident_id", None)
        row.setdefault("vendor_id", None)
        row.setdefault("updated_at", row.get("created_at", ""))
        row.setdefault("closed_at", None)
        row.setdefault("escalation_level", 0)
        row.setdefault("warned", False)

    for row in tables["visits"].values():
        row["technician_id"] = row.pop("tech", None)
        row.setdefault("status", "booked")
        row.setdefault("worked", None)
        row.setdefault("created_at", "")

    return {"format": "fixit", "version": FORMAT_VERSION, "tables": tables, "undo": []}
