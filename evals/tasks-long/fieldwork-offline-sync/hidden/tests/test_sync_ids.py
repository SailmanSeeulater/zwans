"""Ids made by replicas: the suffix, numbers never used twice, order, accepted everywhere."""

from conftest import clock, replicas, seed
from fieldbook import Fieldbook, sync
from fieldbook.io.csv_import import import_assets, import_sites


def test_new_ids_end_in_the_replica_id(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    assert ids["harbour"] == "s1.tab1"
    assert ids["photo"] == "p1.tab1"
    assert b.add_site("Pier").id == "s3.tab2"
    assert b.add_inspector("Eve").id == "u3.tab2"


def test_numbers_count_deleted_ids(fb) -> None:
    first = fb.add_site("One")
    second = fb.add_site("Two")
    fb.remove_site(second.id)
    assert fb.add_site("Three").id == "s3.main"
    fb.remove_site(first.id)
    assert fb.add_site("Four").id == "s4.main"


def test_every_kind_of_record_counts_deleted_numbers(fb) -> None:
    ids = seed(fb)
    fb.remove_photo(ids["photo"])
    assert fb.attach_photo(ids["leak"], "again.jpg").id == "p2.main"
    fb.remove_finding(ids["stuck"])
    assert fb.add_finding(ids["second"], "Again").id == "f4.main"
    fb.remove_inspection(ids["second"])
    assert fb.schedule(ids["school"], ids["doors"]).id == "i3.main"
    fb.remove_asset(ids["door"])
    assert fb.add_asset(ids["school"], "Gym door").id == "a3.main"
    lifts = fb.add_template("Lifts", ["brakes: Brakes work"])
    fb.remove_template(lifts.id)
    assert fb.add_template("Lifts", ["brakes: Brakes work"]).id == "t4.main"


def test_a_record_made_after_a_delete_survives_the_sync(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.remove_finding(ids["stuck"])
    again = a.add_finding(ids["second"], "Door sticks", severity="high")
    assert again.id != ids["stuck"]
    sync(a, b)
    for fb in (a, b):
        assert [f.id for f in fb.findings(site_id=ids["school"])] == [again.id]


def test_numbers_count_ids_deleted_on_another_replica(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    extra = a.add_site("Extra")
    sync(a, b)
    a.remove_site(extra.id)
    sync(a, b)
    assert extra.id == "s3.tab1"
    assert b.add_site("Next").id == "s4.tab2"


def test_numbers_follow_ids_from_other_replicas(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.add_site("A3")
    b.add_site("B3")
    sync(a, b)
    assert a.add_site("A4").id == "s4.tab1"


def test_lists_are_in_id_order(tmp_path) -> None:
    a, b, ids = replicas(tmp_path, names=("main", "tab2"))
    made = [b.add_site(f"B{n}").id for n in range(3)]
    a.add_site("A3")
    sync(a, b)
    for n in range(7):
        a.add_site(f"A{n + 6}")
    expected = ["s1.main", "s2.main", "s3.main", "s3.tab2", "s4.tab2", "s5.tab2", "s6.main",
                "s7.main", "s8.main", "s9.main", "s10.main", "s11.main", "s12.main"]
    assert made == ["s3.tab2", "s4.tab2", "s5.tab2"]
    assert [s.id for s in a.sites()] == expected


def test_old_ids_come_before_new_ones_with_the_same_number(v2_file, tmp_path) -> None:
    a = Fieldbook.open(v2_file, clock=clock(), replica="tab1")
    assert a.add_site("New").id == "s5.tab1"
    b = Fieldbook.memory(clock=clock(), replica="tab2")
    b.add_site("One")
    b.add_site("Two")
    b.add_site("Three")
    b.add_site("Four")
    sync(a, b)
    assert [s.id for s in a.sites()] == ["s1", "s1.tab2", "s2", "s2.tab2", "s3.tab2", "s4",
                                         "s4.tab2", "s5.tab1"]


def test_every_method_takes_new_ids(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    site = b.add_site("Pier")
    asset = b.add_asset(site.id, "Crane")
    inspection = b.schedule(site.id, ids["boiler"], asset_id=asset.id, inspector_id=ids["kim"])
    b.answer(inspection.id, "valve", "yes")
    finding = b.add_finding(inspection.id, "Rust", severity="low")
    b.tag(finding.id, "rust")
    b.retag([site.id, asset.id], add=["new"])
    b.close_findings(site_id=site.id)
    assert b.tagged("new") == [site.id, asset.id]
    assert b.finding(finding.id).status == "closed"


def test_imports_take_new_ids_and_make_them(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    result = import_sites(b, f"id,name,region\n{ids['school']},,east\n,Pier,west\n,Dock,west\n")
    assert result.updated == [ids["school"]]
    assert result.created == ["s3.tab2", "s4.tab2"]
    assets = import_assets(b, f"id,site,name\n{ids['burner']},,Boiler one\n,s4.tab2,Crane\n")
    assert assets.created == ["a3.tab2"]
    assert b.asset("a3.tab2").site_id == "s4.tab2"
    assert b.asset(ids["burner"]).name == "Boiler one"


def test_the_cli_takes_new_ids(cli) -> None:
    site = cli.data("--replica", "tab1", "site", "add", "Depot")
    assert site["id"] == "s1.tab1"
    asset = cli.data("asset", "add", site["id"], "Pump")
    template = cli.data("template", "add", "Pumps", "--question", "runs: Pump runs")
    inspection = cli.data("inspection", "plan", site["id"], template["id"], "--asset",
                          asset["id"])
    assert cli.data("inspection", "answer", inspection["id"], "runs=no")["score"] == 0
    finding = cli.data("finding", "add", inspection["id"], "Pump stalls")
    assert cli.data("tag", finding["id"], "pump")["tags"] == ["pump"]
    assert cli.data("retag", site["id"], asset["id"], "--add", "audit")["changed"]
    assert cli.data("site", "edit", site["id"], "--name", "Pump house")["name"] == "Pump house"
    assert cli.data("finding", "close", finding["id"])["status"] == "closed"
    assert cli.data("site", "show", site["id"])["tags"] == ["audit"]
