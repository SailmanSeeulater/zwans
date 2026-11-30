"""Stamps, deletions and the counter survive saving, old files and backups."""

import json
import shutil

import pytest
from conftest import DATA, clock, replicas, synced_state
from fieldbook import Fieldbook, sync
from fieldbook.errors import SyncError
from fieldbook.store.backup import create_backup, restore_backup


def test_stamps_survive_reopening(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    b.update_site(ids["harbour"], name="B once")
    b.update_site(ids["harbour"], name="B twice")
    b.save()
    a.update_site(ids["harbour"], name="A once")
    a.save()
    a = Fieldbook.open(tmp_path / "tab1.json", clock=clock())
    b = Fieldbook.open(tmp_path / "tab2.json", clock=clock())
    sync(a, b)
    assert a.site(ids["harbour"]).name == "B twice"


def test_deletions_and_the_counter_survive_reopening(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.remove_finding(ids["sign"])
    a.save()
    counter = a.counter
    a = Fieldbook.open(tmp_path / "tab1.json", clock=clock())
    assert a.counter == counter
    sync(a, b)
    assert [f.id for f in b.findings(site_id=ids["harbour"])] == [ids["leak"]]
    assert b.add_finding(ids["first"], "New").id == "f4.tab2"


def test_tag_counters_survive_reopening(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.untag(ids["harbour"], "port")
    a.save()
    a = Fieldbook.open(tmp_path / "tab1.json", clock=clock())
    sync(a, b)
    assert b.site(ids["harbour"]).tags == []


def two_copies(tmp_path):
    for name in ("one.json", "two.json"):
        shutil.copy(DATA / "v2.json", tmp_path / name)
    one = Fieldbook.open(tmp_path / "one.json", clock=clock(), replica="tab1")
    two = Fieldbook.open(tmp_path / "two.json", clock=clock(), replica="tab2")
    return one, two


def test_two_copies_of_an_old_file_sync(tmp_path) -> None:
    one, two = two_copies(tmp_path)
    assert one.counter == two.counter == 0
    assert sync(one, two) == (0, 0)
    one.update_site("s1", name="Harbour depot, east gate")
    two.update_site("s1", region="east")
    two.update_site("s4", name="From two")
    one.update_site("s4", name="From one")
    sync(one, two)
    for fb in (one, two):
        assert fb.site("s1").name == "Harbour depot, east gate"
        assert fb.site("s1").region == "east"
        assert fb.site("s4").name == "From two"  # both at counter 1: tab2 wins


def test_old_fields_are_stamped_at_zero(tmp_path) -> None:
    one, two = two_copies(tmp_path)
    one.untag("s1", "port")
    one.answer("i1", "signage", "no")
    two.tag("s2", "mill")
    sync(two, one)
    for fb in (one, two):
        assert fb.site("s1").tags == []
        assert fb.site("s2").tags == ["heritage", "mill"]
        assert fb.inspection("i1").answers["signage"] == "no"
        assert fb.inspection("i1").score == 33


def test_an_old_version_1_file_syncs_with_a_version_2_copy(tmp_path) -> None:
    shutil.copy(DATA / "v1.json", tmp_path / "one.json")
    shutil.copy(DATA / "v2.json", tmp_path / "two.json")
    one = Fieldbook.open(tmp_path / "one.json", clock=clock(), replica="tab1")
    two = Fieldbook.open(tmp_path / "two.json", clock=clock(), replica="tab2")
    one.close_finding("f1", on="2025-10-21")
    sync(one, two)
    assert two.finding("f1").status == "closed"
    assert two.site("s1").open_findings == 1
    assert [s.id for s in one.sites()] == ["s1", "s2", "s4"]


def test_a_backup_restores_as_a_new_replica(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.remove_site(ids["school"])  # b hasn't seen this
    a.tag(ids["harbour"], "audit")
    a.save()
    backup = create_backup(a.store, a.clock)
    counter = a.counter
    a.update_site(ids["harbour"], name="After the backup")
    a.save()
    restore_backup(backup, tmp_path / "tab1.json", "tab9")
    fb = Fieldbook.open(tmp_path / "tab1.json", clock=clock())
    assert fb.replica == "tab9"
    assert fb.counter == counter
    assert fb.history() == []
    assert fb.site(ids["harbour"]).name == "Harbour depot"
    sync(fb, b)
    for replica in (fb, b):
        assert [s.id for s in replica.sites()] == [ids["harbour"]]
        assert replica.site(ids["harbour"]).tags == ["audit", "port"]
    assert fb.add_site("Pier").id == "s3.tab9"


def test_a_restore_needs_a_new_replica_id(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    backup = create_backup(a.store, a.clock)
    a.update_site(ids["harbour"], name="Kept")
    a.save()
    with pytest.raises(SyncError):
        restore_backup(backup, tmp_path / "tab1.json", "tab1")
    with pytest.raises(SyncError):
        restore_backup(backup, tmp_path / "tab1.json", "Tab 1")
    assert Fieldbook.open(tmp_path / "tab1.json").site(ids["harbour"]).name == "Kept"


def test_an_old_backup_restores(tmp_path) -> None:
    document = json.loads((DATA / "v2.json").read_text("utf-8"))
    document["backup"] = {"made_at": "2025-10-20T08:00:00Z", "counts": {"sites": 3}}
    backup = tmp_path / "old-backup.json"
    backup.write_text(json.dumps(document), "utf-8")
    restore_backup(backup, tmp_path / "restored.json", "tab7")
    fb = Fieldbook.open(tmp_path / "restored.json")
    assert (fb.replica, fb.counter) == ("tab7", 0)
    assert [s.id for s in fb.sites()] == ["s1", "s2", "s4"]
    assert fb.add_site("New").id == "s5.tab7"


def test_the_cli_restores_under_a_new_replica_id(cli) -> None:
    site = cli.data("--replica", "tab1", "site", "add", "Depot")
    backup = cli.data("backup")["backup"]
    cli("site", "remove", site["id"])
    code, _, _ = cli("restore", backup, "--as", "tab1")
    assert code != 0
    assert cli.data("site", "list") == []
    code, _, err = cli("restore", backup, "--as", "tab8")
    assert code == 0, err
    assert cli.data("replica") == {"replica": "tab8", "counter": 1}
    assert [s["id"] for s in cli.data("site", "list")] == [site["id"]]


def test_a_saved_file_doesnt_lose_sync_state_through_a_clone(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.remove_finding(ids["sign"])
    c = a.clone(tmp_path / "tab3.json", "tab3")
    sync(c, b)
    assert synced_state(b) == synced_state(a)
