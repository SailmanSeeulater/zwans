from datetime import date

from conftest import seed
from taskforge.jobs.stale import stale_issues
from taskforge.reports import (
    aging_report,
    burndown_report,
    render_aging,
    render_burndown,
    render_summary,
    render_velocity,
    render_workload,
    summary_report,
    velocity_report,
    workload_report,
)


def test_summary(tracker) -> None:
    seed(tracker)
    data = summary_report(tracker).to_dict()
    assert [row["workspace"] for row in data["rows"]] == ["API", "WEB"]
    web = data["rows"][1]
    assert web["counts"]["review"] == 1
    assert (web["open"], web["total"], web["open_points"]) == (2, 3, 3)
    assert data["total"] == {"open": 3, "total": 4, "open_points": 3}
    assert summary_report(tracker, project="api").to_dict()["rows"][0]["name"] == "Public API"
    text = render_summary(summary_report(tracker))
    assert text.splitlines()[0].split()[:2] == ["Workspace", "Name"]


def test_summary_leaves_out_archived_projects(tracker) -> None:
    seed(tracker)
    tracker.archive_project("API")
    assert [r["workspace"] for r in summary_report(tracker).to_dict()["rows"]] == ["WEB"]


def test_velocity(tracker) -> None:
    seed(tracker)
    report = velocity_report(tracker, project="WEB", weeks=2, today=date(2026, 3, 4))
    data = report.to_dict()
    assert data["workspace"] == "WEB"
    assert data["weeks"][-1] == {"week": "2026-W10", "start": "2026-03-02", "points": 5, "issues": 1}
    assert render_velocity(report).startswith("Velocity for workspace WEB (last 2 weeks)")
    assert velocity_report(tracker, weeks=1).to_dict()["workspace"] is None


def test_burndown(tracker) -> None:
    ids = seed(tracker)
    report = burndown_report(tracker, ids["release"], today=date(2026, 3, 3))
    data = report.to_dict()
    assert (data["workspace"], data["total"]) == ("WEB", 8)
    assert data["days"] == [
        {"date": "2026-03-02", "remaining": 3},
        {"date": "2026-03-03", "remaining": 3},
    ]
    assert render_burndown(report).startswith("Burndown for 1.0 (workspace WEB), 8 points")


def test_workload(tracker) -> None:
    seed(tracker)
    data = workload_report(tracker).to_dict()
    assert data["assignees"]["sam"] == {"open": 2, "points": 3, "by_workspace": {"API": 1, "WEB": 1}}
    assert data["unassigned"] == 1
    text = render_workload(workload_report(tracker))
    assert "API 1, WEB 1" in text


def test_aging(tracker) -> None:
    seed(tracker)
    report = aging_report(tracker, project="WEB", today=date(2026, 3, 20))
    data = report.to_dict()
    assert data["workspace"] == "WEB"
    assert data["buckets"] == {"0-7": 0, "8-30": 2, "31-90": 0, "90+": 0}
    assert render_aging(report).startswith("Open issues by age (workspace WEB)")


def test_stale_issues(tracker) -> None:
    ids = seed(tracker)
    tracker.clock.advance(20 * 86400)
    tracker.comment(ids["login"], "Still on it")
    found = stale_issues(tracker, days=14, project="API")
    assert [(issue.id, days) for issue, days in found] == [("API-1", 20)]
    assert [issue.id for issue, _ in stale_issues(tracker, days=14)] == ["API-1", "WEB-1", "WEB-3"]
