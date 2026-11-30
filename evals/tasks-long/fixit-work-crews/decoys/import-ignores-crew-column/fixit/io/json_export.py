"""The JSON export: buildings, technicians and every order with its visits and parts.

    {"format": "fixit-export", "version": 1, "exported_at": "...",
     "buildings": [...], "technicians": [...], "orders": [...]}

Orders carry the same fields as in a webhook payload plus their description, resident,
visits and parts. The export is for other systems to read, so its shape stays put.
"""

import json

from fixit.ids import sort_key


def _visit(row: dict) -> dict:
    return {
        "id": row["id"],
        "start": row["start"],
        "minutes": row["minutes"],
        "technician_id": row["technician_ids"][0] if row["technician_ids"] else None,
        "technician_ids": list(row["technician_ids"]),
        "status": row["status"],
        "worked": row.get("worked"),
    }


def _order(row: dict, visits: list[dict], parts: list[dict]) -> dict:
    return {
        "id": row["id"],
        "building_id": row["building_id"],
        "unit_id": row["unit_id"],
        "title": row["title"],
        "description": row.get("description", ""),
        "category": row["category"],
        "priority": row["priority"],
        "status": row["status"],
        "resident_id": row.get("resident_id"),
        "assignee": row["assignees"][0] if row["assignees"] else None,
        "assignees": list(row["assignees"]),
        "vendor_id": row.get("vendor_id"),
        "created_at": row["created_at"],
        "due_at": row["due_at"],
        "closed_at": row.get("closed_at"),
        "visits": [_visit(visit) for visit in visits],
        "parts": [
            {"part": part["part"], "quantity": part["quantity"], "technician_id": part["technician_id"]}
            for part in parts
        ],
    }


def export_document(fx) -> dict:
    store = fx.store
    visits: dict[str, list[dict]] = {}
    for row in store.rows("visits"):
        visits.setdefault(row["order_id"], []).append(row)
    parts: dict[str, list[dict]] = {}
    for row in store.rows("parts"):
        parts.setdefault(row["order_id"], []).append(row)
    for listed in visits.values():
        listed.sort(key=lambda row: (row["start"], sort_key(row["id"])))
    return {
        "format": "fixit-export",
        "version": 1,
        "exported_at": fx.clock(),
        "buildings": [
            {**row, "units": store.find("units", building_id=row["id"])}
            for row in store.rows("buildings")
        ],
        "technicians": [
            {
                "id": row["id"],
                "name": row["name"],
                "email": row["email"],
                "skills": row["skills"],
                "active": row["active"],
            }
            for row in store.rows("technicians")
        ],
        "orders": [
            _order(row, visits.get(row["id"], []), parts.get(row["id"], []))
            for row in store.rows("orders")
        ],
    }


def json_text(fx) -> str:
    return json.dumps(export_document(fx), indent=2, ensure_ascii=False) + "\n"
