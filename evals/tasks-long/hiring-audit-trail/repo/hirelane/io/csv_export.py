"""Exporting candidates as CSV, in the columns the importer reads (forgotten candidates are
left out)."""

import csv
import io

from hirelane.io.csv_import import COLUMNS


def candidates_csv(hl) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for candidate in hl.list_candidates():
        applications = hl.applications(candidate_id=candidate.id)
        writer.writerow(
            [
                candidate.id,
                candidate.name,
                ";".join(candidate.emails),
                candidate.phone,
                candidate.birth_date or "",
                candidate.address,
                "" if candidate.salary_expectation is None else candidate.salary_expectation,
                candidate.source,
                ";".join(candidate.tags),
                ";".join(application.job_id for application in applications),
            ]
        )
    return out.getvalue()
