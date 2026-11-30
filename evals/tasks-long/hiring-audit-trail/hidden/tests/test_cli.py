import json


def test_adding_and_showing_a_candidate(cli) -> None:
    code, out, _ = cli(
        "candidate", "add", "Ada Lovelace", "--email", "ada@example.com", "--salary", "55k"
    )
    assert code == 0
    assert out.strip() == "Added c1 Ada Lovelace"
    code, out, _ = cli("candidate", "show", "c1")
    assert "Ada Lovelace  [c1]" in out
    assert "expects  55000" in out
    code, out, _ = cli("--json", "candidate", "show", "c1")
    assert json.loads(out)["salary_expectation"] == 55000


def test_errors_go_to_stderr(cli) -> None:
    code, out, err = cli("candidate", "show", "c7")
    assert code == 1
    assert err.strip() == "error: No candidate 'c7'."


def test_a_hire_from_the_command_line(cli) -> None:
    cli("job", "add", "Data Analyst", "--openings", "1")
    cli("candidate", "add", "Ada Lovelace", "--email", "ada@example.com")
    assert cli("apply", "c1", "j1")[1].strip() == "Added a1 (c1 -> j1)"
    assert cli("interview", "schedule", "a1", "2026-03-05 14:00", "--interviewer", "kim")[0] == 0
    assert cli("scorecard", "submit", "i1", "--rating", "3", "--recommendation", "yes")[0] == 0
    assert cli("offer", "create", "a1", "--salary", "60,000", "--start", "2026-05-01")[0] == 0
    assert cli("offer", "send", "o1")[0] == 0
    assert cli("offer", "accept", "o1")[0] == 0
    code, out, _ = cli("--json", "application", "a1")
    assert json.loads(out)["stage"] == "hired"
    assert "closed" in cli("job", "list")[1]


def test_tags_notes_and_search(cli) -> None:
    cli("candidate", "add", "Ada Lovelace")
    cli("candidate", "add", "Grace Hopper")
    cli("tag", "c1", "c2", "--with", "spring")
    cli("note", "add", "c2", "Navy background")
    assert [line.split()[0] for line in cli("search", "navy")[1].splitlines()] == ["c2"]
    assert len(cli("candidate", "list", "--tag", "spring")[1].splitlines()) == 2
    cli("untag", "c1", "spring")
    assert len(cli("candidate", "list", "--tag", "spring")[1].splitlines()) == 1


def test_undo_and_history(cli) -> None:
    cli("candidate", "add", "Ada")
    cli("note", "add", "c1", "Hello")
    assert cli("undo")[1].strip() == "Undid add note"
    assert cli("note", "list", "c1")[1].strip() == ""
    assert cli("history")[1].strip().endswith("add candidate  (1 rows)")


def test_import_and_export(cli, tmp_path) -> None:
    source = tmp_path / "people.csv"
    source.write_text("name,email,tags\nAda,ada@example.com,python\n", encoding="utf-8")
    code, out, _ = cli("import", str(source))
    assert out.strip() == "Imported people.csv: 1 created, 0 updated, 0 unchanged, 0 applications"
    assert "ada@example.com" in cli("export", "csv")[1]
    document = json.loads(cli("export", "candidate", "c1")[1])
    assert document["candidate"]["tags"] == ["python"]
    assert cli("export", "packet", "c1")[1].startswith("Ada [c1]")


def test_forget(cli) -> None:
    cli("candidate", "add", "Ada Lovelace", "--email", "ada@example.com")
    assert cli("forget", "c1")[1].strip() == "Forgot c1"
    assert cli("candidate", "list")[1].strip() == ""
    assert "(forgotten)" in cli("candidate", "list", "--all")[1]


def test_scheduled_jobs_and_outbox(cli) -> None:
    cli("job", "add", "Analyst")
    cli("candidate", "add", "Ada", "--email", "ada@example.com")
    cli("apply", "c1", "j1")
    cli("reject", "a1", "--reason", "not a fit")
    assert "rejection" in cli("outbox")[1]
    assert cli("deliver")[1].strip() == "Sent 1, retrying 0, failed 0"
    assert (cli.path.parent / "outbox.log").read_text(encoding="utf-8").startswith("To: ada@")
    assert cli("auto-reject")[1].strip() == "Rejected 0 stale applications"


def test_reports(cli) -> None:
    cli("job", "add", "Analyst")
    cli("candidate", "add", "Ada", "--source", "meetup")
    cli("apply", "c1", "j1")
    out = cli("report", "funnel")[1]
    assert out.splitlines()[2].split()[:2] == ["applied", "1"]
    data = json.loads(cli("--json", "report", "sources")[1])
    assert data[0]["source"] == "meetup"


def test_backup_and_restore(cli) -> None:
    cli("candidate", "add", "Ada")
    out = cli("backup")[1]
    saved = out.strip().removeprefix("Saved ")
    cli("candidate", "add", "Grace")
    assert cli("restore", saved)[1].strip() == "Restored 1 candidates"
    assert len(cli("candidate", "list")[1].splitlines()) == 1
