"""Rules 2, 7, 9 and 10 on the command line: new spellings, old ones with a note on stderr,
JSON keys, CSV columns and the default workspace."""

import csv
import io
import json

import pytest
from conftest import START, keys_in
from taskforge.cli.main import main

OLD_COMMAND = 'taskforge: "project" is deprecated, use "workspace"'
OLD_OPTION = 'taskforge: "--project" is deprecated, use "--workspace"'


@pytest.fixture
def run(tmp_path, capsys, monkeypatch):
    """run(db_name, *argv) -> (code, out, err), each db a file of its own, all set up the
    same way: workspaces WEB and API, milestone 1.0 in WEB, WEB-1 and API-1, and in.csv."""
    monkeypatch.setenv("TASKFORGE_NOW", START)
    for name in ("TASKFORGE_DB", "TASKFORGE_PROJECT", "TASKFORGE_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "in.csv").write_text("title,assignee\nSearch box,kim\n")
    made = set()

    def call(db: str, *argv: str):
        capsys.readouterr()
        code = main(["--db", str(tmp_path / db), *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    def runner(db: str, *argv: str):
        if db not in made:
            made.add(db)
            call(db, "workspace", "add", "WEB", "Website", "--lead", "sam")
            call(db, "workspace", "add", "API", "Public API")
            call(db, "milestone", "add", "1.0", "--workspace", "WEB", "--due", "2026-04-01")
            call(db, "issue", "add", "Login", "--workspace", "WEB", "--assignee", "sam",
                 "--milestone", "1.0", "--estimate", "3")
            call(db, "issue", "add", "Rate limits", "--workspace", "API", "--assignee", "sam")
        return call(db, *[arg.replace("@CSV", str(tmp_path / "in.csv")) for arg in argv])

    return runner


WITH_OPTION = [
    ("issue", "add", "Search", "{opt}", "WEB"),
    ("issue", "list", "{opt}", "API"),
    ("milestone", "add", "2.0", "{opt}", "API"),
    ("report", "summary", "{opt}", "WEB"),
    ("report", "velocity", "{opt}", "WEB"),
    ("import", "@CSV", "{opt}", "API"),
    ("export", "csv", "{opt}", "WEB"),
    ("webhook", "add", "https://hooks.example/x", "--secret", "s", "{opt}", "WEB"),
    ("stale", "--days", "0", "{opt}", "API"),
]


def spelled(argv, option: str) -> list[str]:
    return [option if arg == "{opt}" else arg for arg in argv]


@pytest.mark.parametrize("argv", WITH_OPTION, ids=[" ".join(a[:2]) for a in WITH_OPTION])
def test_the_workspace_option_and_its_old_spelling(run, argv) -> None:
    new = run("new.json", *spelled(argv, "--workspace"))
    old = run("old.json", *spelled(argv, "--project"))
    assert new[0] == 0
    assert new[2] == ""
    assert old[:2] == new[:2]
    assert old[2].splitlines() == [OLD_OPTION]


@pytest.mark.parametrize("argv", WITH_OPTION[:2], ids=[" ".join(a[:2]) for a in WITH_OPTION[:2]])
def test_the_old_option_with_an_equals_sign(run, argv) -> None:
    new = run("new.json", *spelled(argv, "--workspace"))
    joined = []
    for arg in spelled(argv, "--project"):
        if joined and joined[-1] == "--project":
            joined[-1] = f"--project={arg}"
        else:
            joined.append(arg)
    old = run("old.json", *joined)
    assert old[:2] == new[:2]
    assert old[2].splitlines() == [OLD_OPTION]


def test_the_note_is_printed_once(run) -> None:
    code, out, err = run("db.json", "issue", "list", "--project", "WEB", "--project", "API")
    assert code == 0
    assert out.split()[0] == "API-1"
    assert err.splitlines() == [OLD_OPTION]


WORKSPACE_COMMANDS = [
    ("add", "OPS", "Operations", "--lead", "lee"),
    ("list",),
    ("show", "WEB"),
    ("edit", "WEB", "--name", "Web shop"),
    ("archive", "API"),
    ("unarchive", "API"),
]


@pytest.mark.parametrize("argv", WORKSPACE_COMMANDS, ids=[" ".join(a) for a in WORKSPACE_COMMANDS])
def test_the_workspace_command_and_its_old_name(run, argv) -> None:
    if argv[0] == "unarchive":
        run("new.json", "workspace", "archive", "API")
        run("old.json", "workspace", "archive", "API")
    new = run("new.json", "workspace", *argv)
    old = run("old.json", "project", *argv)
    assert (new[0], new[2]) == (0, "")
    assert old[:2] == new[:2]
    assert old[2].splitlines() == [OLD_COMMAND]
    assert "project" not in new[1].lower()


def test_an_error_with_the_old_command(run) -> None:
    code, out, err = run("db.json", "project", "show", "NOPE")
    assert (code, out) == (1, "")
    assert sorted(err.splitlines()) == sorted([OLD_COMMAND, "error: No workspace 'NOPE'."])


JSON_COMMANDS = [
    ("workspace", "list"),
    ("issue", "list"),
    ("find", "workspace:WEB"),
    ("milestone", "list"),
    ("report", "summary"),
    ("report", "workload"),
    ("webhook", "list"),
]


@pytest.mark.parametrize("argv", JSON_COMMANDS, ids=[" ".join(a) for a in JSON_COMMANDS])
def test_json_output_has_no_project_keys(run, argv) -> None:
    run("db.json", "webhook", "add", "https://hooks.example/x", "--workspace", "WEB", "--secret", "s")
    code, out, err = run("db.json", "--json", *argv)
    assert (code, err) == (0, "")
    keys = keys_in(json.loads(out))
    assert not {"project", "projects", "by_project"} & keys


def test_json_shapes(run) -> None:
    assert json.loads(run("db.json", "--json", "issue", "show", "WEB-1")[1])["workspace"] == "WEB"
    rows = json.loads(run("db.json", "--json", "report", "summary")[1])["rows"]
    assert [r["workspace"] for r in rows] == ["API", "WEB"]
    aging = json.loads(run("db.json", "--json", "report", "aging", "--workspace", "API")[1])
    assert aging["workspace"] == "API"
    burndown = json.loads(run("db.json", "--json", "report", "burndown", "m1")[1])
    assert burndown["workspace"] == "WEB"
    workload = json.loads(run("db.json", "--json", "report", "workload")[1])
    assert workload["assignees"]["sam"]["by_workspace"] == {"API": 1, "WEB": 1}
    exported = json.loads(run("db.json", "export", "json", "WEB")[1])
    assert exported["workspace"]["key"] == "WEB"
    assert "project" not in exported
    assert not {"project", "projects"} & keys_in(exported)


def test_csv_export_columns(run) -> None:
    code, out, _ = run("db.json", "export", "csv")
    rows = list(csv.DictReader(io.StringIO(out)))
    assert out.splitlines()[0].split(",")[:3] == ["id", "workspace", "title"]
    assert [(r["id"], r["workspace"]) for r in rows] == [("API-1", "API"), ("WEB-1", "WEB")]


@pytest.mark.parametrize("column", ["Workspace", "project", "proj", "Project Key"])
def test_csv_import_columns(run, tmp_path, column) -> None:
    source = tmp_path / "cols.csv"
    source.write_text(f"title,{column}\nKeys,API\n")
    code, out, err = run("db.json", "import", str(source))
    assert (code, out, err) == (0, "1 created, 0 updated, 0 skipped\n", "")
    assert json.loads(run("db.json", "--json", "issue", "show", "API-2")[1])["title"] == "Keys"


SETTINGS = [
    ('default_workspace = "web"\n', {}, "WEB"),
    ('default_project = "web"\n', {}, "WEB"),
    ('default_workspace = "api"\ndefault_project = "web"\n', {}, "API"),
    ('default_workspace = "web"\n', {"TASKFORGE_WORKSPACE": "api"}, "API"),
    ('default_workspace = "web"\n', {"TASKFORGE_PROJECT": "api"}, "API"),
    ("", {"TASKFORGE_WORKSPACE": "web", "TASKFORGE_PROJECT": "api"}, "WEB"),
]


@pytest.mark.parametrize(("toml", "environ", "expected"), SETTINGS)
def test_the_default_workspace(run, tmp_path, monkeypatch, toml, environ, expected) -> None:
    run("db.json", "issue", "list")  # set up the file first
    (tmp_path / "taskforge.toml").write_text(toml)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    code, out, err = run("db.json", "issue", "add", "Defaulted")
    assert (code, err) == (0, "")
    assert out == f"Filed {expected}-2 Defaulted\n"
