"""Upgrading data files written by older releases.

Version 1 (taskforge 1.x) kept each table as a list at the top of the document:

    {"version": 1,
     "projects": [{"key": "WEB", "name": "Website", "lead": "sam", "counter": 3}],
     "issues": [{"key": "WEB-1", "project_key": "WEB", "title": "...", "status": "open",
                 "priority": "high", "labels": "auth,ui", "assignee": "sam",
                 "created": "2025-11-02T10:00:00Z"}],
     "comments": [{"id": 1, "issue": "WEB-1", "author": "kim", "text": "...",
                   "created": "..."}]}

Version 2 is the current one (see jsonstore). Upgrades happen in memory; the file is
written in the current version the next time it is saved.
"""

import copy

from taskforge.errors import StoreError

FORMAT_VERSION = 2

V1_STATUSES = {
    "open": "todo",
    "in progress": "in_progress",
    "in_progress": "in_progress",
    "resolved": "done",
    "closed": "closed",
}


def upgrade(document: dict) -> dict:
    if document.get("format", "taskforge") != "taskforge":
        raise StoreError("This is not a taskforge data file.")
    version = document.get("version", 1)
    if not isinstance(version, int) or version < 1:
        raise StoreError(f"Unknown data file version {version!r}.")
    if version > FORMAT_VERSION:
        raise StoreError(
            f"This data file was written by a newer taskforge (version {version}); "
            f"this one reads up to version {FORMAT_VERSION}."
        )
    document = copy.deepcopy(document)
    if version == 1:
        document = v1_to_v2(document)
    return document


def v1_to_v2(old: dict) -> dict:
    projects = {}
    for row in old.get("projects", []):
        projects[row["key"]] = {
            "id": row["key"],
            "name": row.get("name", row["key"]),
            "description": "",
            "lead": row.get("lead", ""),
            "archived": False,
            "next_number": int(row.get("counter", 0)) + 1,
            "created_at": row.get("created", ""),
            "updated_at": row.get("created", ""),
        }
    issues = {}
    for row in old.get("issues", []):
        labels = sorted({part.strip() for part in row.get("labels", "").split(",") if part.strip()})
        status = V1_STATUSES.get(row.get("status", "open"), "todo")
        assignee = row.get("assignee", "")
        reporter = row.get("reporter", "")
        issues[row["key"]] = {
            "id": row["key"],
            "project": row["project_key"],
            "title": row["title"],
            "type": "task",
            "status": status,
            "priority": row.get("priority", "medium"),
            "description": row.get("description", ""),
            "assignee": assignee,
            "reporter": reporter,
            "labels": labels,
            "estimate": None,
            "milestone_id": None,
            "watchers": sorted({name for name in (assignee, reporter) if name}),
            "created_at": row.get("created", ""),
            "updated_at": row.get("created", ""),
            "resolved_at": row.get("created", "") if status in ("done", "closed") else None,
        }
    comments = {}
    for row in old.get("comments", []):
        comment_id = f"cm{row['id']}"
        comments[comment_id] = {
            "id": comment_id,
            "issue_id": row["issue"],
            "body": row.get("text", ""),
            "author": row.get("author", ""),
            "created_at": row.get("created", ""),
        }
    return {
        "format": "taskforge",
        "version": 2,
        "tables": {"projects": projects, "issues": issues, "comments": comments},
        "undo": [],
    }
