"""Issues as CSV, one row per issue, in id order; the columns the importer reads back."""

import csv
import io

COLUMNS = (
    "id",
    "project",
    "title",
    "type",
    "status",
    "priority",
    "assignee",
    "reporter",
    "labels",
    "estimate",
    "milestone",
    "created_at",
    "resolved_at",
)


def csv_text(tracker, project: str | None = None) -> str:
    milestones = {m.id: m.name for m in tracker.milestones()}
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for issue in tracker.list_issues(project=project):
        writer.writerow(
            [
                issue.id,
                issue.project,
                issue.title,
                issue.type,
                issue.status,
                issue.priority,
                issue.assignee,
                issue.reporter,
                ";".join(issue.labels),
                "" if issue.estimate is None else issue.estimate,
                milestones.get(issue.milestone_id or "", ""),
                issue.created_at,
                issue.resolved_at or "",
            ]
        )
    return out.getvalue()
