"""The 2.x command line tests, run against 3.0: the old spellings still work, the output
says workspace, and stderr carries the deprecation lines."""

import json

OLD_COMMAND = 'taskforge: "project" is deprecated, use "workspace"'
OLD_OPTION = 'taskforge: "--project" is deprecated, use "--workspace"'


def setup(cli) -> None:
    cli("project", "add", "WEB", "Website", "--lead", "sam")
    cli("project", "add", "API", "Public API")
    cli("milestone", "add", "1.0", "--project", "WEB", "--due", "2026-04-01")
    cli("issue", "add", "Login times out", "--project", "WEB", "--type", "bug",
        "--assignee", "sam", "--label", "auth", "--estimate", "3", "--milestone", "1.0")
    cli("issue", "add", "Rate limits", "--project", "API", "--assignee", "sam")


def test_projects_from_the_command_line(cli) -> None:
    code, out, _ = cli("project", "add", "WEB", "Website", "--lead", "sam")
    assert (code, out) == (0, "Added workspace WEB Website\n")
    cli("issue", "add", "Login", "--project", "WEB")
    code, out, _ = cli("project", "show", "WEB")
    assert out.splitlines()[:3] == ["Workspace WEB: Website", "Lead: sam", "Issues: 1 open, 1 in all"]
    code, out, _ = cli("project", "list")
    assert out.split() == ["WEB", "Website", "1", "open"]
    code, out, _ = cli("--json", "project", "show", "WEB")
    assert json.loads(out)["open_issues"] == 1
    assert cli("project", "archive", "WEB")[1] == "Archived workspace WEB\n"
    assert cli("project", "list")[1] == "No workspaces.\n"


def test_errors_go_to_stderr(cli) -> None:
    code, out, err = cli("project", "show", "XYZ")
    assert (code, out) == (1, "")
    assert sorted(err.splitlines()) == sorted([OLD_COMMAND, "error: No workspace 'XYZ'."])
    code, _, err = cli("issue", "add", "Orphan")
    assert code == 1
    assert err == "error: No workspace given (use --workspace or set default_workspace).\n"


def test_issues_from_the_command_line(cli) -> None:
    setup(cli)
    code, out, _ = cli("issue", "show", "WEB-1")
    assert out.splitlines()[:2] == ["WEB-1  Login times out  [todo]", "Workspace: Website (WEB)"]
    assert cli("issue", "status", "WEB-1", "in_progress")[1] == "WEB-1: todo -> in_progress\n"
    code, out, err = cli("issue", "list", "--project", "API")
    assert out.split()[0] == "API-1"
    assert err.splitlines() == [OLD_OPTION]
    code, out, _ = cli("--json", "issue", "show", "WEB-1")
    assert json.loads(out)["workspace"] == "WEB"
    assert "project" not in json.loads(out)


def test_the_default_project(cli, tmp_path, monkeypatch) -> None:
    setup(cli)
    monkeypatch.setenv("TASKFORGE_PROJECT", "API")
    assert cli("issue", "add", "Pagination")[1] == "Filed API-2 Pagination\n"


def test_finding_and_filters(cli) -> None:
    setup(cli)
    code, out, _ = cli("find", "project:WEB", "login")
    assert out.split()[0] == "WEB-1"
    code, out, _ = cli("filter", "save", "web", "project:WEB", "is:open")
    assert out == "Saved filter f1 web: workspace:WEB is:open\n"
    assert cli("filter", "run", "web")[1].split()[0] == "WEB-1"


def test_reports_from_the_command_line(cli) -> None:
    setup(cli)
    code, out, _ = cli("report", "summary")
    assert out.splitlines()[0].startswith("Workspace")
    code, out, _ = cli("--json", "report", "summary", "--project", "WEB")
    assert json.loads(out)["rows"][0]["workspace"] == "WEB"
    code, out, _ = cli("report", "velocity", "--project", "WEB")
    assert out.startswith("Velocity for workspace WEB")
    code, out, _ = cli("--json", "report", "workload")
    assert json.loads(out)["assignees"]["sam"]["by_workspace"] == {"API": 1, "WEB": 1}


def test_import_export_and_backups(cli, tmp_path) -> None:
    setup(cli)
    source = tmp_path / "in.csv"
    source.write_text("title,assignee\nSearch box,kim\n")
    assert cli("import", str(source), "--project", "WEB")[1] == "1 created, 0 updated, 0 skipped\n"
    code, out, _ = cli("export", "csv", "--project", "WEB")
    assert out.splitlines()[0].startswith("id,workspace,title")
    assert len(out.splitlines()) == 3
    code, out, _ = cli("export", "json", "WEB")
    assert json.loads(out)["workspace"]["name"] == "Website"
    assert cli("backup")[0] == 0
    code, out, _ = cli("backups")
    assert "2 workspaces, 3 issues" in out


def test_undo_and_history(cli) -> None:
    setup(cli)
    cli("project", "edit", "WEB", "--name", "Web shop")
    assert cli("history")[1].splitlines()[0].endswith("update workspace  (1 row)")
    assert cli("undo")[1] == "Undid update workspace\n"


def test_webhooks_and_mail(cli) -> None:
    setup(cli)
    code, out, _ = cli("webhook", "add", "https://hooks.example/x", "--event", "project.updated",
                       "--project", "WEB", "--secret", "s")
    assert out == "Added wh1   https://hooks.example/x  workspace.updated  [workspace WEB]\n"
    cli("project", "edit", "WEB", "--lead", "kim")
    code, out, _ = cli("--json", "webhook", "list")
    assert json.loads(out)[0]["workspace"] == "WEB"
    code, out, _ = cli("mail")
    assert "[WEB] WEB-1 created: Login times out" in out
    assert cli("stale", "--days", "0", "--project", "API")[1].startswith(
        "Stale issues in workspace API"
    )
