import pytest
from conftest import seed
from fieldbook.errors import NotFound, ValidationError


def test_a_site_is_added_and_read_back(fb) -> None:
    site = fb.add_site("Harbour depot", address="1 Quay Road", region="north", tags=["Port"])
    assert fb.site(site.id) == site
    assert site.name == "Harbour depot"
    assert site.tags == ["port"]
    assert site.open_findings == 0
    assert site.last_inspected is None


def test_ids_count_up_from_the_highest(fb) -> None:
    first = fb.add_site("One")
    second = fb.add_site("Two")
    assert (first.id, second.id) == ("s1.main", "s2.main")
    assert fb.add_asset(first.id, "Pump").id == "a1.main"


def test_a_site_needs_a_name(fb) -> None:
    with pytest.raises(ValidationError):
        fb.add_site("  ")
    assert fb.sites() == []


def test_sites_are_listed_in_id_order_and_filtered(fb) -> None:
    ids = [fb.add_site(f"Site {n}", region="north" if n % 2 else "south").id for n in range(12)]
    assert [s.id for s in fb.sites()] == ids
    assert [s.id for s in fb.sites(region="NORTH")] == ids[1::2]


def test_updating_a_site_changes_only_what_is_given(fb) -> None:
    site = fb.add_site("Depot", address="Old Road")
    updated = fb.update_site(site.id, name="Harbour depot", region="north")
    assert (updated.name, updated.address, updated.region) == ("Harbour depot", "Old Road",
                                                               "north")


def test_unknown_sites_are_not_found(fb) -> None:
    with pytest.raises(NotFound):
        fb.site("s9")
    with pytest.raises(NotFound):
        fb.add_asset("s9", "Pump")


def test_asset_serials_are_unique_ignoring_case(fb) -> None:
    site = fb.add_site("Depot")
    fb.add_asset(site.id, "Boiler", serial="BX-1")
    with pytest.raises(ValidationError):
        fb.add_asset(site.id, "Other boiler", serial="bx-1")
    assert len(fb.assets()) == 1


def test_assets_are_listed_by_site(fb) -> None:
    ids = seed(fb)
    assert [a.id for a in fb.assets(site_id=ids["harbour"])] == [ids["burner"]]
    assert [a.id for a in fb.assets(kind="door")] == [ids["door"]]


def test_removing_a_site_removes_everything_at_it(fb) -> None:
    ids = seed(fb)
    fb.remove_site(ids["harbour"])
    assert [s.id for s in fb.sites()] == [ids["school"]]
    assert [a.id for a in fb.assets()] == [ids["door"]]
    assert [i.id for i in fb.inspections()] == [ids["second"]]
    assert [f.id for f in fb.findings()] == [ids["stuck"]]
    with pytest.raises(NotFound):
        fb.photo(ids["photo"])


def test_removing_an_asset_removes_its_inspections(fb) -> None:
    ids = seed(fb)
    fb.remove_asset(ids["burner"])
    assert [i.id for i in fb.inspections()] == [ids["second"]]
    assert fb.site(ids["harbour"]).open_findings == 0


def test_inspectors_are_deactivated_not_removed(fb) -> None:
    ids = seed(fb)
    fb.deactivate_inspector(ids["kim"])
    assert [i.id for i in fb.inspectors(active_only=True)] == [ids["ola"]]
    with pytest.raises(ValidationError):
        fb.schedule(ids["harbour"], ids["boiler"], inspector_id=ids["kim"])


def test_inspector_emails_are_unique(fb) -> None:
    fb.add_inspector("Kim", "kim@fieldwork.example")
    with pytest.raises(ValidationError):
        fb.add_inspector("Kim again", "KIM@fieldwork.example")
