"""Replica ids: choosing them, keeping them, cloning."""

import json

import pytest
from conftest import clock, replicas, seed, synced_state
from fieldbook import Fieldbook
from fieldbook.errors import FieldbookError, NothingToUndo, SyncError


def test_a_new_replica_is_main_unless_told(path) -> None:
    assert Fieldbook.memory().replica == "main"
    assert Fieldbook.memory(replica="tab2").replica == "tab2"
    assert Fieldbook.open(path).replica == "main"


def test_the_replica_id_is_saved_in_a_version_3_file(path) -> None:
    fb = Fieldbook.open(path, clock=clock(), replica="tab2")
    fb.add_site("Depot")
    fb.save()
    document = json.loads(path.read_text("utf-8"))
    assert document["version"] == 3
    assert document["replica"] == "tab2"


def test_a_file_keeps_its_replica_id(path) -> None:
    fb = Fieldbook.open(path, clock=clock(), replica="tab2")
    fb.add_site("Depot")
    fb.save()
    assert Fieldbook.open(path).replica == "tab2"
    assert Fieldbook.open(path, replica="tab2").replica == "tab2"
    with pytest.raises(SyncError):
        Fieldbook.open(path, replica="tab3")


@pytest.mark.parametrize("name", ["Tab2", "2tab", "", "abcdefghijklm", "tab-2", "tab.2", "t b"])
def test_replica_ids_must_fit_the_pattern(path, name) -> None:
    with pytest.raises(SyncError):
        Fieldbook.open(path, replica=name)


@pytest.mark.parametrize("name", ["t", "tab2", "abcdefghijkl"])
def test_good_replica_ids(name) -> None:
    assert Fieldbook.memory(replica=name).replica == name


def test_an_old_file_takes_the_replica_id_it_is_opened_with(v2_file) -> None:
    fb = Fieldbook.open(v2_file, replica="tab3")
    assert fb.replica == "tab3"
    assert fb.counter == 0
    assert fb.add_site("New depot").id == "s5.tab3"
    fb.save()
    document = json.loads(v2_file.read_text("utf-8"))
    assert (document["version"], document["replica"]) == (3, "tab3")


def test_an_old_file_opened_without_a_replica_id_is_main(v1_file) -> None:
    fb = Fieldbook.open(v1_file)
    assert fb.replica == "main"
    assert [s.id for s in fb.sites()] == ["s1", "s2", "s4"]


def test_a_clone_has_the_same_records_under_a_new_id(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    assert (a.replica, b.replica) == ("tab1", "tab2")
    assert b.counter == a.counter > 0
    assert synced_state(b) == synced_state(a)
    assert b.site(ids["harbour"]).open_findings == 2
    assert b.inspection(ids["first"]).score == 67
    assert [hit.id for hit in b.search("leak")] == [ids["leak"]]
    again = Fieldbook.open(tmp_path / "tab2.json")
    assert again.replica == "tab2"
    assert synced_state(again) == synced_state(a)


def test_a_clone_starts_without_undo_history_or_settings(tmp_path) -> None:
    a = Fieldbook.open(tmp_path / "a.json", clock=clock(), replica="tab1")
    ids = seed(a)
    a.set_setting("report_title", "Round")
    b = a.clone(tmp_path / "b.json", "tab2")
    assert b.history() == []
    assert b.setting("report_title") == "Inspection report"
    with pytest.raises(NothingToUndo):
        b.undo()
    with pytest.raises(NothingToUndo):
        a.undo()  # cloning clears the source's history too
    assert a.site(ids["harbour"]).name == "Harbour depot"


def test_clone_errors(tmp_path) -> None:
    a, _, _ = replicas(tmp_path)
    with pytest.raises(SyncError):
        a.clone(tmp_path / "c.json", "tab1")
    with pytest.raises(SyncError):
        a.clone(tmp_path / "c.json", "Tab 3")
    with pytest.raises(FieldbookError):
        a.clone(tmp_path / "tab2.json", "tab3")
    assert not (tmp_path / "c.json").exists()


def test_the_cli_takes_the_replica_from_the_option_or_the_environment(cli, monkeypatch) -> None:
    site = cli.data("--replica", "tab4", "site", "add", "Depot")
    assert site["id"] == "s1.tab4"
    assert cli.data("replica") == {"replica": "tab4", "counter": 1}
    other = cli.path.with_name("other.json")
    monkeypatch.setenv("FIELDBOOK_REPLICA", "tab5")
    assert cli.data("site", "add", "Pier", db=other)["id"] == "s1.tab5"
    assert cli.data("replica", db=other)["replica"] == "tab5"


def test_the_cli_refuses_another_replica_id_for_an_existing_file(cli) -> None:
    cli.data("--replica", "tab4", "site", "add", "Depot")
    code, _, _ = cli("--replica", "tab6", "site", "list")
    assert code != 0
    assert cli.data("replica")["replica"] == "tab4"


def test_the_cli_clones(cli) -> None:
    site = cli.data("--replica", "tab1", "site", "add", "Depot")
    copy = cli.path.with_name("copy.json")
    cli.data("clone", str(copy), "tab2")
    assert cli.data("replica", db=copy) == {"replica": "tab2", "counter": 1}
    assert [s["id"] for s in cli.data("site", "list", db=copy)] == [site["id"]]
    code, _, _ = cli("clone", str(copy), "tab3")
    assert code != 0
