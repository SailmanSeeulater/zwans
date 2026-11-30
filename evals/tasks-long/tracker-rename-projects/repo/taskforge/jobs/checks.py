"""`taskforge check`: consistency checks over the data file.

Reports problems instead of fixing them: issues pointing at missing projects or
milestones, numbers at or above their project's counter, comments on missing issues,
milestones of missing projects, and an index that disagrees with the issues.
"""

from taskforge import ids


def check(tracker) -> list[str]:
    store = tracker.store
    problems = []
    projects = {row["id"]: row for row in store.rows("projects")}
    milestones = {row["id"]: row for row in store.rows("milestones")}
    for row in store.rows("issues"):
        key, number = ids.split_issue_id(row["id"])
        project = projects.get(row["project"])
        if project is None:
            problems.append(f"{row['id']}: no project {row['project']!r}")
            continue
        if key != row["project"]:
            problems.append(f"{row['id']}: filed under project {row['project']}")
        if number >= project["next_number"]:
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
        if row["project"] not in projects:
            problems.append(f"{row['id']}: no project {row['project']!r}")
    return problems
