"""The command line: repeated --assignee, assign with several technicians, fixit crew ..."""

import json


def setup(cli) -> None:
    for argv in (
        ("building", "add", "Elm Court"),
        ("unit", "add", "b1", "2A"),
        ("tech", "add", "Tom Baker", "--skill", "plumbing"),
        ("tech", "add", "Ann Lee", "--skill", "electrical"),
        ("tech", "add", "Raj Patel", "--skill", "plumbing"),
        ("tech", "add", "Kim Novak", "--skill", "plumbing", "--skill", "electrical"),
        ("order", "add", "u1", "Boiler swap", "--category", "plumbing",
         "--assignee", "t1", "--assignee", "Raj Patel"),
        ("order", "add", "u1", "Leaking tap", "--category", "plumbing"),
    ):
        code, _, err = cli(*argv)
        assert code == 0, err


def crew(cli, order_id: str) -> list[str]:
    code, out, err = cli("--json", "order", "show", order_id)
    assert code == 0, err
    return json.loads(out)["assignees"]


def test_add_with_a_crew(cli) -> None:
    setup(cli)
    assert crew(cli, "wo1") == ["t1", "t3"]
    assert crew(cli, "wo2") == []


def test_show_prints_the_crew(cli) -> None:
    setup(cli)
    code, out, _ = cli("order", "show", "wo1")
    assert "  Crew: Tom Baker (t1, lead), Raj Patel (t3)" in out.splitlines()
    code, out, _ = cli("order", "show", "wo2")
    assert "  Crew: -" in out.splitlines()
    assert "Assignee:" not in out


def test_assign_sets_the_whole_crew(cli) -> None:
    setup(cli)
    code, _, err = cli("order", "assign", "wo2", "Kim Novak", "t1")
    assert code == 0, err
    assert crew(cli, "wo2") == ["t4", "t1"]
    assert cli("order", "assign", "wo1", "t3")[0] == 0
    assert crew(cli, "wo1") == ["t3"]


def test_crew_commands(cli) -> None:
    setup(cli)
    assert cli("crew", "add", "wo1", "Kim Novak")[0] == 0
    assert crew(cli, "wo1") == ["t1", "t3", "t4"]
    assert cli("crew", "lead", "wo1", "t4")[0] == 0
    assert crew(cli, "wo1") == ["t4", "t1", "t3"]
    assert cli("crew", "remove", "wo1", "Tom Baker")[0] == 0
    assert crew(cli, "wo1") == ["t4", "t3"]


def test_crew_errors_exit_non_zero(cli) -> None:
    setup(cli)
    code, _, err = cli("crew", "add", "wo1", "t2")  # Ann doesn't do plumbing
    assert code != 0
    assert err.startswith("error: ")
    code, _, err = cli("crew", "remove", "wo1", "t2")  # not a member
    assert code != 0
    code, _, err = cli("crew", "add", "wo1", "t3")  # already a member
    assert code != 0
    assert crew(cli, "wo1") == ["t1", "t3"]


def test_crew_changes_undo(cli) -> None:
    setup(cli)
    cli("crew", "add", "wo1", "t4")
    assert cli("undo")[0] == 0
    assert crew(cli, "wo1") == ["t1", "t3"]


def test_conflicts_name_every_clashing_member(cli) -> None:
    setup(cli)
    assert cli("visit", "add", "wo1", "2026-03-02T09:00")[0] == 0
    cli("order", "assign", "wo2", "t3", "t1")
    code, _, err = cli("visit", "add", "wo2", "2026-03-02T09:30")
    assert code != 0
    assert "t1" in err and "t3" in err
    code, out, _ = cli("--json", "visit", "list", "--technician", "t3")
    assert [visit["id"] for visit in json.loads(out)] == ["v1"]
