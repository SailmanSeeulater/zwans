"""Upgrades of data files written by earlier versions.

Version 1 (fieldbook 1.x) kept each table at the top of the document, findings inside the
inspection they came from, tags as one comma-separated string and inspectors as plain names
on each inspection. Version 2 has a "tables" object, findings in a table of their own
(carrying their inspection's site and asset), an inspectors table and tags as lists.
Version 3 makes the file a replica: a replica id, a counter, stamps and tombstones. A file
from before version 3 becomes a replica at counter 0 with every field stamped (0, its new
replica id), every tag added at 0, nothing deleted, and no undo history.

`upgrade` takes a document of any known version and returns it in the current one. It
never changes the document it was given.
"""

import copy

from fieldbook.errors import StoreError
from fieldbook.replica import DEFAULT, check_replica, stamp_all

FORMAT_VERSION = 3


def upgrade(document: dict, replica: str = DEFAULT) -> dict:
    version = document.get("version", 1)
    if not isinstance(version, int) or version < 1:
        raise StoreError(f"Unknown data file version {version!r}.")
    if version > FORMAT_VERSION:
        raise StoreError(
            f"This data file was written by a newer fieldbook (version {version}); "
            f"this one reads up to version {FORMAT_VERSION}."
        )
    data = copy.deepcopy(document)
    if version == 1:
        data = _v1_to_v2(data)
    if version <= 2:
        data = _v2_to_v3(data, check_replica(replica))
    return data


def _tags(value) -> list[str]:
    if isinstance(value, list):
        return sorted({str(tag).strip().lower() for tag in value if str(tag).strip()})
    if not value:
        return []
    return sorted({part.strip().lower() for part in str(value).split(",") if part.strip()})


def _v1_to_v2(data: dict) -> dict:
    tables: dict[str, dict] = {
        "sites": {},
        "assets": {},
        "templates": {},
        "inspections": {},
        "findings": {},
        "photos": {},
        "inspectors": {},
    }
    for key, row in data.get("sites", {}).items():
        tables["sites"][key] = {**row, "tags": _tags(row.get("tags"))}
    for key, row in data.get("assets", {}).items():
        tables["assets"][key] = {**row, "tags": _tags(row.get("tags"))}
    for key, row in data.get("templates", {}).items():
        tables["templates"][key] = row

    names = sorted(
        {row["inspector"] for row in data.get("inspections", {}).values() if row.get("inspector")}
    )
    inspector_ids = {}
    for number, name in enumerate(names, start=1):
        inspector_ids[name] = f"u{number}"
        tables["inspectors"][f"u{number}"] = {
            "id": f"u{number}",
            "name": name,
            "email": "",
            "active": True,
        }

    for key, row in data.get("inspections", {}).items():
        row = dict(row)
        findings = row.pop("findings", [])
        name = row.pop("inspector", None)
        row["inspector_id"] = inspector_ids.get(name) if name else None
        tables["inspections"][key] = row
        for finding in findings:
            tables["findings"][finding["id"]] = {
                **finding,
                "inspection_id": key,
                "site_id": row["site_id"],
                "asset_id": row.get("asset_id"),
                "tags": _tags(finding.get("tags")),
            }
    return {
        "format": "fieldbook",
        "version": 2,
        "tables": tables,
        "settings": data.get("settings", {}),
        "undo": [],
    }


def _v2_to_v3(data: dict, replica: str) -> dict:
    tables = data.get("tables", {})
    stamps = {
        table: {key: stamp_all(table, row, [0, replica]) for key, row in rows.items()}
        for table, rows in tables.items()
    }
    return {
        "format": "fieldbook",
        "version": 3,
        "replica": replica,
        "counter": 0,
        "tables": tables,
        "stamps": stamps,
        "tombstones": {},
        "settings": data.get("settings", {}),
        "undo": [],
    }
