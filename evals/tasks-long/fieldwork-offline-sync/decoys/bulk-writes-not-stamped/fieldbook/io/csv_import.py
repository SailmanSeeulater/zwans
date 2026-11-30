"""Importing sites and assets from CSV.

Sites: columns `id`, `name`, `address`, `region`, `tags`, `notes`. Assets: `id`, `site`
(a site id or a site's exact name), `name`, `kind`, `serial`, `tags`. Only `name` (or
`id`) is required in the header; other columns may be left out.

A row with an `id` updates that record: its non-empty cells replace the fields, and its
tags are added to the record's. A row without one creates a record. An import is one undo
step; a bad row stops it with an ImportProblem naming the line, and nothing is imported.
"""

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

from fieldbook import ids
from fieldbook.errors import FieldbookError, ImportProblem
from fieldbook.events import Event
from fieldbook.text import clean_tags, fold

SITE_FIELDS = ("name", "address", "region", "notes")
ASSET_FIELDS = ("name", "kind", "serial")


@dataclass
class ImportResult:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)


def _rows(text: str, required: str) -> list[tuple[int, dict]]:
    reader = csv.DictReader(io.StringIO(text))
    header = [name.strip() for name in reader.fieldnames or []]
    if required not in header and "id" not in header:
        raise ImportProblem(1, f"the header needs a {required!r} or an 'id' column")
    reader.fieldnames = header
    rows = []
    for row in reader:
        cells = {key: (value or "").strip() for key, value in row.items() if key}
        if any(cells.values()):
            rows.append((reader.line_num, cells))
    return rows


class _Allocator:
    """Hands out new ids for one table, counting up from the highest one ever used."""

    def __init__(self, store, table: str) -> None:
        self.table = table
        self.replica = store.replica
        self.number = ids.highest_number(store, table) + 1

    def __call__(self) -> str:
        record_id = ids.make_id(self.table, self.number, self.replica)
        self.number += 1
        return record_id


def _merge(row: dict, cells: dict, names: tuple[str, ...]) -> bool:
    changed = False
    for name in names:
        value = cells.get(name, "")
        if value and row.get(name) != value:
            row[name] = value
            changed = True
    if cells.get("tags"):
        tags = sorted(set(row.get("tags", [])) | set(clean_tags(cells["tags"])))
        if tags != row.get("tags", []):
            row["tags"] = tags
            changed = True
    return changed


def import_sites(fb, text: str) -> ImportResult:
    result = ImportResult()
    store = fb.store
    with fb.operation("import sites"):
        new_id = _Allocator(store, "sites")
        written: list[dict] = []
        for line, cells in _rows(text, "name"):
            try:
                if cells.get("id"):
                    site_id = ids.check(cells["id"], "sites")
                    row = store.get("sites", site_id)
                    if row is None:
                        raise ImportProblem(line, f"no site {site_id}")
                    if _merge(row, cells, SITE_FIELDS):
                        written.append(row)
                        result.updated.append(site_id)
                    else:
                        result.unchanged.append(site_id)
                    continue
                if not cells.get("name"):
                    raise ImportProblem(line, "a new site needs a name")
                row = {
                    "id": new_id(),
                    "name": cells["name"],
                    "address": cells.get("address", ""),
                    "region": cells.get("region", ""),
                    "tags": clean_tags(cells.get("tags", "")),
                    "notes": cells.get("notes", ""),
                    "created_at": fb.clock(),
                    "open_findings": 0,
                    "last_inspected": None,
                }
                written.append(row)
                result.created.append(row["id"])
            except ImportProblem:
                raise
            except (FieldbookError, ValueError) as exc:
                raise ImportProblem(line, str(exc)) from None
        store.put_many("sites", written)
        for row in written:
            name = "site.added" if row["id"] in result.created else "site.changed"
            fb.bus.publish(Event(name, {**row, "changed": list(SITE_FIELDS)}))
    return result


def _find_site(store, cell: str) -> str | None:
    if store.has("sites", cell):
        return cell
    for row in store.rows("sites"):
        if fold(row["name"]) == fold(cell):
            return row["id"]
    return None


def import_assets(fb, text: str) -> ImportResult:
    result = ImportResult()
    store = fb.store
    with fb.operation("import assets"):
        new_id = _Allocator(store, "assets")
        written: list[dict] = []
        serials = {
            fold(row["serial"]): row["id"] for row in store.rows("assets") if row.get("serial")
        }
        for line, cells in _rows(text, "name"):
            try:
                serial = cells.get("serial", "")
                if cells.get("id"):
                    asset_id = ids.check(cells["id"], "assets")
                    row = store.get("assets", asset_id)
                    if row is None:
                        raise ImportProblem(line, f"no asset {asset_id}")
                else:
                    site_id = _find_site(store, cells.get("site", ""))
                    if site_id is None:
                        raise ImportProblem(line, f"no site {cells.get('site', '')!r}")
                    if not cells.get("name"):
                        raise ImportProblem(line, "a new asset needs a name")
                    row = {"id": new_id(), "site_id": site_id, "name": cells["name"],
                           "kind": "", "serial": "", "tags": [], "created_at": fb.clock()}
                if serial and serials.get(fold(serial), row["id"]) != row["id"]:
                    raise ImportProblem(line, f"serial {serial} is already used")
                if serial:
                    serials[fold(serial)] = row["id"]
                if cells.get("id"):
                    if _merge(row, cells, ASSET_FIELDS):
                        written.append(row)
                        result.updated.append(row["id"])
                    else:
                        result.unchanged.append(row["id"])
                else:
                    _merge(row, cells, ASSET_FIELDS)
                    written.append(row)
                    result.created.append(row["id"])
            except ImportProblem:
                raise
            except (FieldbookError, ValueError) as exc:
                raise ImportProblem(line, str(exc)) from None
        store.put_many("assets", written)
        for row in written:
            name = "asset.added" if row["id"] in result.created else "asset.changed"
            fb.bus.publish(Event(name, row))
    return result


def import_file(fb, path: Path, kind: str) -> ImportResult:
    text = Path(path).read_text(encoding="utf-8-sig")
    if kind == "sites":
        return import_sites(fb, text)
    if kind == "assets":
        return import_assets(fb, text)
    raise FieldbookError(f"Can't import {kind}; only sites and assets.")
