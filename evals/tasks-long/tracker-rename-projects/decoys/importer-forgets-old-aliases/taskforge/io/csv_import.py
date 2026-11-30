"""Importing issues from CSV.

The first row names the columns (any order, any case; unknown columns are ignored):
id, workspace, title, type, status, priority, assignee, reporter, labels (separated by
";"), estimate, milestone (its name) and description. Spreadsheets exported from other
trackers often use other names, so a few aliases are read too (see ALIASES).

A row with an `id` updates that issue: every non-empty cell replaces the issue's value
(labels replace the issue's labels; status is set directly, without the workflow). A row
without an id files a new issue in its workspace, or in the default workspace when it has
none. The whole import is one undo step; any problem stops it with ImportProblem naming
the line, and nothing is changed.
"""

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

from taskforge import workflow
from taskforge.errors import ImportProblem, TrackerError
from taskforge.services.issues import check_estimate, clean_labels
from taskforge.compat import renamed_keyword

KNOWN = (
    "id",
    "workspace",
    "title",
    "type",
    "status",
    "priority",
    "assignee",
    "reporter",
    "labels",
    "estimate",
    "milestone",
    "description",
)

ALIASES = {
    "key": "id",
    "issue": "id",
    "summary": "title",
    "issue type": "type",
    "owner": "assignee",
    "tags": "labels",
    "points": "estimate",
    "story points": "estimate",
    "project": "workspace",
    "proj": "workspace",
    "workspace key": "workspace",
}


@dataclass
class ImportResult:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    skipped: int = 0

    def summary(self) -> str:
        return f"{len(self.created)} created, {len(self.updated)} updated, {self.skipped} skipped"


def column_name(header: str) -> str | None:
    name = " ".join(header.strip().lower().replace("_", " ").split())
    name = ALIASES.get(name, name).replace(" ", "_")
    return name if name in KNOWN else None


def read_rows(text: str) -> list[tuple[int, dict[str, str]]]:
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        return []
    names = [column_name(cell) for cell in header]
    rows = []
    for number, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        row: dict[str, str] = {}
        for name, cell in zip(names, cells, strict=False):
            if name is not None and cell.strip() and name not in row:
                row[name] = cell.strip()
        rows.append((number, row))
    return rows


@renamed_keyword("default_project", "default_workspace")
def import_csv(tracker, source: str | Path, default_workspace: str | None = None) -> ImportResult:
    text = Path(source).read_text(encoding="utf-8-sig") if isinstance(source, Path) else source
    result = ImportResult()
    default = default_workspace or tracker.settings.default_workspace
    with tracker.operation("import"):
        for line, row in read_rows(text):
            try:
                if "id" in row:
                    _update(tracker, row, result)
                else:
                    _create(tracker, row, default, result)
            except ImportProblem:
                raise
            except TrackerError as exc:
                raise ImportProblem(line, str(exc)) from None
    return result


def _milestone_id(tracker, workspace: str, name: str | None) -> str | None:
    if not name:
        return None
    return tracker.milestones_service.find(workspace, name).id


def _create(tracker, row: dict[str, str], default: str | None, result: ImportResult) -> None:
    workspace = row.get("workspace") or default
    if not workspace:
        raise TrackerError("no workspace for this row (add a workspace column or use --workspace).")
    if "title" not in row:
        raise TrackerError("a new issue needs a title.")
    issue = tracker.issues.create(
        workspace,
        row["title"],
        type=row.get("type", "task"),
        priority=row.get("priority", "medium"),
        description=row.get("description", ""),
        assignee=row.get("assignee", ""),
        reporter=row.get("reporter", ""),
        labels=row.get("labels", "").split(";") if row.get("labels") else (),
        estimate=row.get("estimate"),
        milestone_id=_milestone_id(tracker, workspace, row.get("milestone")),
    )
    if "status" in row and workflow.check_status(row["status"]) != issue.status:
        tracker.issues.transition(issue.id, row["status"], force=True)
    result.created.append(issue.id)


def _update(tracker, row: dict[str, str], result: ImportResult) -> None:
    issue = tracker.issues.get(row["id"])
    if "workspace" in row and row["workspace"].upper() != issue.workspace:
        raise TrackerError(f"{issue.id} is in workspace {issue.workspace}, not {row['workspace']}.")
    changes = {}
    for name in ("title", "type", "priority", "description", "reporter"):
        if name in row:
            changes[name] = row[name]
    if "estimate" in row:
        changes["estimate"] = check_estimate(row["estimate"])
    if "milestone" in row:
        changes["milestone_id"] = _milestone_id(tracker, issue.workspace, row["milestone"])
    before = issue.to_row()
    tracker.issues.update(issue.id, **changes)
    if "labels" in row:
        wanted = clean_labels(row["labels"].split(";"))
        current = tracker.issues.get(issue.id)
        if wanted != current.labels:
            current.labels = wanted
            tracker.issues.save(current, ["labels"])
    if "assignee" in row:
        tracker.issues.assign(issue.id, row["assignee"])
    if "status" in row:
        tracker.issues.transition(issue.id, row["status"], force=True)
    after = tracker.issues.get(issue.id).to_row()
    before.pop("updated_at")
    after.pop("updated_at")
    if before == after:
        result.skipped += 1
    else:
        result.updated.append(issue.id)
