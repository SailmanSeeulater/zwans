"""The whole audit trail as CSV, one row per entry in `seq` order; the diff is JSON text."""

import csv
import io
import json

COLUMNS = (
    "seq",
    "op",
    "at",
    "actor",
    "action",
    "record_type",
    "record_id",
    "candidate",
    "change",
    "diff",
)


def audit_csv(hl) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for entry in hl.audit():
        writer.writerow(
            [
                entry.seq,
                entry.op,
                entry.at,
                entry.actor,
                entry.action,
                entry.record_type,
                entry.record_id,
                entry.candidate or "",
                entry.change,
                json.dumps(entry.diff, ensure_ascii=False, sort_keys=True),
            ]
        )
    return out.getvalue()
