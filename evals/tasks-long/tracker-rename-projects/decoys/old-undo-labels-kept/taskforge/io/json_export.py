"""Everything about one workspace as a JSON document, for archiving or moving elsewhere.

    {"format": "taskforge-export", "version": 1, "exported_at": "...",
     "workspace": {...}, "milestones": [...], "issues": [{..., "comments": [...]}]}
"""

import json
from pathlib import Path

from taskforge.compat import renamed_function


def export_workspace(tracker, key: str) -> dict:
    workspace = tracker.workspace(key)
    issues = []
    for issue in tracker.list_issues(workspace=workspace.key):
        data = issue.to_dict()
        data["comments"] = [comment.to_dict() for comment in tracker.comments(issue.id)]
        issues.append(data)
    return {
        "format": "taskforge-export",
        "version": 1,
        "exported_at": tracker.clock(),
        "workspace": workspace.to_dict(),
        "milestones": [m.to_dict() for m in tracker.milestones(workspace=workspace.key)],
        "issues": issues,
    }


export_project = renamed_function(export_workspace, "export_project")


def write_export(tracker, key: str, path: Path) -> Path:
    document = export_workspace(tracker, key)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
