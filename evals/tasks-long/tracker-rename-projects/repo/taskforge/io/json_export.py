"""Everything about one project as a JSON document, for archiving or moving elsewhere.

    {"format": "taskforge-export", "version": 1, "exported_at": "...",
     "project": {...}, "milestones": [...], "issues": [{..., "comments": [...]}]}
"""

import json
from pathlib import Path


def export_project(tracker, key: str) -> dict:
    project = tracker.project(key)
    issues = []
    for issue in tracker.list_issues(project=project.key):
        data = issue.to_dict()
        data["comments"] = [comment.to_dict() for comment in tracker.comments(issue.id)]
        issues.append(data)
    return {
        "format": "taskforge-export",
        "version": 1,
        "exported_at": tracker.clock(),
        "project": project.to_dict(),
        "milestones": [m.to_dict() for m in tracker.milestones(project=project.key)],
        "issues": issues,
    }


def write_export(tracker, key: str, path: Path) -> Path:
    document = export_project(tracker, key)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
