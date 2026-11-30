"""Exporting a list's subscribers as CSV, in the columns the importer reads (plus status)."""

import csv
import io

from mailroom.models import Subscriber


def export_rows(subscribers: list[Subscriber]) -> list[dict]:
    field_names = sorted({name for s in subscribers for name in s.fields})
    rows = []
    for subscriber in subscribers:
        row = {
            "email": subscriber.email,
            "name": subscriber.name,
            "tags": ";".join(subscriber.tags),
            "status": subscriber.status,
            "joined": subscriber.created_at,
        }
        for name in field_names:
            row[f"field:{name}"] = subscriber.fields.get(name, "")
        rows.append(row)
    return rows


def csv_text(subscribers: list[Subscriber]) -> str:
    rows = export_rows(subscribers)
    columns = ["email", "name", "tags", "status", "joined"]
    columns += sorted({key for row in rows for key in row if key.startswith("field:")})
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()
