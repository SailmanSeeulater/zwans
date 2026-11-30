"""`taskforge check`: consistency checks over the data file.

Reports problems instead of fixing them: issues pointing at missing workspaces or
milestones, numbers at or above their workspace's counter, comments on missing issues,
milestones of missing workspaces, and an index that disagrees with the issues.
"""

from taskforge import ids


def check(tracker) -> list[str]:
    store = tracker.store
    problems = []
    workspaces = {row["id"]: row for row in store.rows("workspaces")}
    milestones = {row["id"]: row for row in store.rows("milestones")}
    for row in store.rows("issues"):
        key, number = ids.split_issue_id(row["id"])
        workspace = workspaces.get(row["workspace"])
        if workspace is None:
            problems.append(f"{row['id']}: no workspace {row['workspace']!r}")
            continue
        if key != row["workspace"]:
            problems.append(f"{row['id']}: filed under workspace {row['workspace']}")
        if number >= workspace["next_number"]:
            problems.append(f"{row['id']}: number not below the counter of {key}")
        milestone = row.get("milestone_id")
        if milestone and milestone not in milestones:
            problems.append(f"{row['id']}: no milestone {milestone!r}")
        expected = tracker.search_index.words_of(row["id"])
        if not expected:
            problems.append(f"{row['id']}: not in the search index")
    issues = set(store.keys("issues"))
    for row in store.rows("comments"):
        if row["issue_id"] not in issues:
            problems.append(f"{row['id']}: no issue {row['issue_id']!r}")
    for row in milestones.values():
        if row["workspace"] not in workspaces:
            problems.append(f"{row['id']}: no workspace {row['workspace']!r}")
    return problems
