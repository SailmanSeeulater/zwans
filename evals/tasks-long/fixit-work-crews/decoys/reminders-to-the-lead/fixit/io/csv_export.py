"""Exporting work orders as CSV, one row per order in id order."""

import csv
import io

COLUMNS = (
    "id",
    "building",
    "unit",
    "title",
    "category",
    "priority",
    "status",
    "assignee",
    "assignees",
    "created_at",
    "due_at",
    "closed_at",
)


def order_rows(store) -> list[dict[str, str]]:
    rows = []
    for order in store.rows("orders"):
        rows.append(
            {
                "id": order["id"],
                "building": order["building_id"],
                "unit": order["unit_id"],
                "title": order["title"],
                "category": order["category"],
                "priority": order["priority"],
                "status": order["status"],
                "assignee": order["assignees"][0] if order["assignees"] else "",
                "assignees": ";".join(order["assignees"]),
                "created_at": order["created_at"],
                "due_at": order["due_at"],
                "closed_at": order.get("closed_at") or "",
            }
        )
    return rows


def csv_text(fx) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(order_rows(fx.store))
    return out.getvalue()
