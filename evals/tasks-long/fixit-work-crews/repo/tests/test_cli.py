import json


def setup(cli) -> None:
    for argv in (
        ("building", "add", "Elm Court", "--manager", "mia@elm.example"),
        ("unit", "add", "b1", "2A"),
        ("tech", "add", "Tom Baker", "--skill", "plumbing", "--hours", "mon-fri 08:00-16:00"),
        ("tech", "add", "Raj Patel", "--skill", "plumbing", "--skill", "carpentry"),
        ("order", "add", "u1", "Leaking tap", "--category", "plumbing", "--assignee", "t1"),
        ("order", "add", "u1", "Broken door", "--category", "carpentry"),
    ):
        code, _, err = cli(*argv)
        assert code == 0, err


def test_adding_and_showing(cli) -> None:
    setup(cli)
    code, out, _ = cli("order", "show", "wo1")
    assert code == 0
    assert "Leaking tap" in out
    assert "  Assignee: Tom Baker (t1)" in out.splitlines()
    code, out, _ = cli("order", "show", "wo2")
    assert "  Assignee: -" in out.splitlines()


def test_assign_by_name_and_list(cli) -> None:
    setup(cli)
    code, _, err = cli("order", "assign", "wo2", "raj patel")
    assert code == 0, err
    code, out, _ = cli("--json", "order", "list", "--assignee", "t2")
    assert [order["id"] for order in json.loads(out)] == ["wo2"]
    assert json.loads(out)[0]["assignee"] == "t2"


def test_errors_exit_non_zero(cli) -> None:
    setup(cli)
    code, _, err = cli("order", "assign", "wo2", "t1")
    assert code == 1
    assert err.startswith("error: ")
    code, _, err = cli("order", "show", "wo9")
    assert code == 1


def test_visits_and_conflicts(cli) -> None:
    setup(cli)
    assert cli("visit", "add", "wo1", "2026-03-02T09:00")[0] == 0
    code, _, err = cli("order", "add", "u1", "Shower", "--category", "plumbing", "--assignee", "t1")
    code, _, err = cli("visit", "add", "wo3", "2026-03-02T09:30")
    assert code == 1
    assert "t1" in err
    code, out, _ = cli("--json", "visit", "list", "--technician", "t1")
    assert [visit["id"] for visit in json.loads(out)] == ["v1"]


def test_tech_orders_and_find(cli) -> None:
    setup(cli)
    code, out, _ = cli("--json", "tech", "orders", "t1")
    assert [order["id"] for order in json.loads(out)] == ["wo1"]
    code, out, _ = cli("--json", "order", "find", "assignee:none")
    assert [order["id"] for order in json.loads(out)] == ["wo2"]


def test_export_and_ical(cli, tmp_path) -> None:
    setup(cli)
    cli("visit", "add", "wo1", "2026-03-02T09:00")
    code, out, _ = cli("export", "csv")
    assert out.splitlines()[1].startswith("wo1,b1,u1,Leaking tap,")
    target = tmp_path / "tom.ics"
    assert cli("ical", "Tom Baker", "--out", str(target))[0] == 0
    assert "UID:v1@fixit" in target.read_text("utf-8")


def test_reports_and_undo(cli) -> None:
    setup(cli)
    code, out, _ = cli("--json", "report", "workload")
    data = json.loads(out)
    assert [row["open_orders"] for row in data["technicians"]] == [1, 0]
    code, out, _ = cli("undo")
    assert out.strip() == "Undid: create order"
    code, out, _ = cli("--json", "order", "list")
    assert [order["id"] for order in json.loads(out)] == ["wo1"]


def test_deactivate(cli) -> None:
    setup(cli)
    assert cli("tech", "deactivate", "t1")[0] == 0
    code, out, _ = cli("--json", "order", "show", "wo1")
    order = json.loads(out)
    assert (order["assignee"], order["status"]) == (None, "new")


def test_import_file(cli, tmp_path) -> None:
    setup(cli)
    source = tmp_path / "orders.csv"
    source.write_text("unit,title,category,tech\nu1,Radiator,plumbing,Raj Patel\n", "utf-8")
    code, out, err = cli("import", str(source))
    assert code == 0, err
    code, out, _ = cli("--json", "order", "show", "wo3")
    assert json.loads(out)["assignee"] == "t2"


def test_check_and_backup(cli) -> None:
    setup(cli)
    code, out, _ = cli("check")
    assert out.strip() == "No problems found"
    code, out, _ = cli("backup")
    assert code == 0
    assert "backups" in out
