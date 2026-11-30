"""Every way of changing records is synced: imports, bulk changes, removals, the CLI."""

from conftest import replicas, synced_state
from fieldbook import Fieldbook, sync
from fieldbook.io.csv_import import import_assets, import_sites


def test_imported_sites_are_synced(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    result = import_sites(a, f"id,name,region,tags\n{ids['school']},,east,listed\n,Pier,west,\n")
    assert sync(a, b) == (0, 2)
    assert b.site(ids["school"]).region == "east"
    assert b.site(ids["school"]).tags == ["listed", "school"]
    assert b.site(result.created[0]).name == "Pier"


def test_imported_assets_are_synced(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    result = import_assets(a, f"id,site,name,serial\n{ids['door']},,,FD-70\n,{ids['school']},Gym door,\n")
    sync(a, b)
    assert b.asset(ids["door"]).serial == "FD-70"
    assert b.asset(result.created[0]).name == "Gym door"
    assert [hit.id for hit in b.search("gym")] == [result.created[0]]


def test_bulk_retagging_is_synced(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.retag([ids["harbour"], ids["burner"], ids["stuck"]], add=["audit"], remove=["gas"])
    b.tag(ids["burner"], "boiler")
    sync(a, b)
    assert b.tagged("audit") == [ids["harbour"], ids["burner"], ids["stuck"]]
    assert b.asset(ids["burner"]).tags == ["audit", "boiler"]


def test_bulk_closing_is_synced(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    assert a.close_findings(site_id=ids["harbour"], on="2026-03-06") == [ids["leak"], ids["sign"]]
    sync(a, b)
    for finding_id in (ids["leak"], ids["sign"]):
        finding = b.finding(finding_id)
        assert (finding.status, finding.closed_on) == ("closed", "2026-03-06")
    assert b.site(ids["harbour"]).open_findings == 0
    assert b.open_findings() == [ids["stuck"]]


def test_removing_an_asset_is_synced_with_what_hangs_off_it(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.remove_asset(ids["burner"])
    assert sync(a, b) == (0, 5)  # asset, inspection, two findings, a photo
    assert [i.id for i in b.inspections()] == [ids["second"]]
    assert b.site(ids["harbour"]).open_findings == 0
    assert b.site(ids["harbour"]).last_inspected is None


def test_other_changes_are_synced(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.caption_photo(ids["photo"], "Return pipe, close up")
    a.assign(ids["second"], ids["kim"])
    a.reschedule(ids["second"], "2026-03-12")
    a.update_finding(ids["stuck"], due="2026-03-15", notes="Hinge broken")
    a.update_asset(ids["door"], kind="fire door")
    a.update_inspector(ids["ola"], name="Ola Berg-Lind")
    a.cancel_inspection(ids["second"])
    sync(a, b)
    assert synced_state(a) == synced_state(b)
    assert b.photo(ids["photo"]).caption == "Return pipe, close up"
    inspection = b.inspection(ids["second"])
    assert (inspection.inspector_id, inspection.scheduled, inspection.status) == (
        ids["kim"],
        "2026-03-12",
        "cancelled",
    )


def test_the_cli_syncs_two_files(cli) -> None:
    site = cli.data("--replica", "tab1", "site", "add", "Depot", "--tag", "port")
    other = cli.path.with_name("tab2.json")
    cli.data("clone", str(other), "tab2")
    cli.data("site", "edit", site["id"], "--region", "north")
    pier = cli.data("site", "add", "Pier", db=other)
    cli.data("untag", site["id"], "port", db=other)
    assert cli.data("sync", str(other)) == {"changed_here": 2, "changed_there": 1}
    for db in (cli.path, other):
        sites = cli.data("site", "list", db=db)
        assert [s["id"] for s in sites] == [site["id"], pier["id"]]
        assert (sites[0]["region"], sites[0]["tags"]) == ("north", [])
    assert cli.data("replica") == {"replica": "tab1", "counter": 3}
    assert cli.data("replica", db=other) == {"replica": "tab2", "counter": 3}
    assert cli.data("sync", str(other)) == {"changed_here": 0, "changed_there": 0}


def test_the_cli_refuses_to_sync_a_twin_or_a_missing_file(cli) -> None:
    cli.data("site", "add", "Depot")
    twin = cli.path.with_name("twin.json")
    twin.write_bytes(cli.path.read_bytes())
    cli.data("site", "add", "Only in the twin", db=twin)
    code, _, _ = cli("sync", str(twin))
    assert code != 0
    assert len(cli.data("site", "list")) == 1
    code, _, _ = cli("sync", str(cli.path.with_name("missing.json")))
    assert code != 0


def test_a_synced_file_reopens_the_same(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.update_site(ids["harbour"], name="A")
    b.add_site("Pier")
    sync(a, b)
    a.save()
    b.save()
    a2 = Fieldbook.open(tmp_path / "tab1.json")
    b2 = Fieldbook.open(tmp_path / "tab2.json")
    assert synced_state(a2) == synced_state(b2) == synced_state(a)
    assert a2.counter == b2.counter == a.counter
    assert sync(a2, b2) == (0, 0)
