"""Upgrading data files written by older releases.

Version 1 (taskforge 1.x) kept each table as a list at the top of the document:

    {"version": 1,
     "projects": [{"key": "WEB", "name": "Website", "lead": "sam", "counter": 3}],
     "issues": [{"key": "WEB-1", "project_key": "WEB", "title": "...", "status": "open",
                 "priority": "high", "labels": "auth,ui", "assignee": "sam",
                 "created": "2025-11-02T10:00:00Z"}],
     "comments": [{"id": 1, "issue": "WEB-1", "author": "kim", "text": "...",
                   "created": "..."}]}

Version 2 (taskforge 2.x) is version 3 with the old name for workspaces: a table
`projects`, and a `project` field in issues, milestones and subscriptions; saved filters
said `project:` and subscriptions `project.created` and so on.

Version 3 is the current one (see jsonstore). Upgrades happen in memory; the file is
written in the current version the next time it is saved.
"""

import copy

from taskforge.compat import new_events, reword, reword_query
from taskforge.errors import StoreError

FORMAT_VERSION = 3
RENAMED_FIELD = ("issues", "milestones", "subscriptions")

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
        version = 2
    if version == 2:
        document = v2_to_v3(document)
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


def v3_row(table: str, row: dict | None) -> dict | None:
    """A row of a version 2 table as version 3 has it."""
    if row is None:
        return None
    row = dict(row)
    if table in RENAMED_FIELD and "project" in row:
        row["workspace"] = row.pop("project")
    if table == "filters" and "query" in row:
        row["query"] = reword_query(row["query"])
    if table == "subscriptions" and "events" in row:
        row["events"] = new_events(row["events"])
    if table == "outbox":
        row["event"] = new_events([row["event"]])[0]
        if "project" in row.get("payload", {}):
            row["payload"] = {
                ("workspace" if k == "project" else k): v for k, v in row["payload"].items()
            }
    return row


def v3_table(name: str) -> str:
    return "workspaces" if name == "projects" else name


def v2_to_v3(old: dict) -> dict:
    """Projects become workspaces, in the tables and in the undo history. Messages already
    in the outbox and mails already queued stay exactly as they were."""
    tables = {}
    for name, rows in old.get("tables", {}).items():
        tables[v3_table(name)] = {key: v3_row(name, row) for key, row in rows.items()}
    undo = []
    for entry in old.get("undo", []):
        changes = [
            {
                **change,
                "table": v3_table(change["table"]),
                "before": v3_row(change["table"], change.get("before")),
            }
            for change in entry.get("changes", [])
        ]
        undo.append({**entry, "label": reword(entry.get("label", "")), "changes": changes})
    return {**old, "version": 3, "tables": tables, "undo": undo}
