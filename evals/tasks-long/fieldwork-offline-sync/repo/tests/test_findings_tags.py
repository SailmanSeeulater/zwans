import pytest
from conftest import seed
from fieldbook.errors import ValidationError


def test_a_finding_carries_its_inspection_site_and_asset(fb) -> None:
    ids = seed(fb)
    finding = fb.finding(ids["leak"])
    assert (finding.site_id, finding.asset_id) == (ids["harbour"], ids["burner"])
    assert finding.status == "open"


def test_open_findings_are_counted_on_the_site(fb) -> None:
    ids = seed(fb)
    assert fb.site(ids["harbour"]).open_findings == 2
    fb.close_finding(ids["leak"], on="2026-03-03")
    assert fb.site(ids["harbour"]).open_findings == 1
    assert fb.finding(ids["leak"]).closed_on == "2026-03-03"
    fb.reopen_finding(ids["leak"])
    assert fb.site(ids["harbour"]).open_findings == 2
    assert fb.finding(ids["leak"]).closed_on is None


def test_closing_twice_is_an_error(fb) -> None:
    ids = seed(fb)
    fb.close_finding(ids["sign"])
    with pytest.raises(ValidationError):
        fb.close_finding(ids["sign"])


def test_severity_is_checked(fb) -> None:
    ids = seed(fb)
    with pytest.raises(ValidationError):
        fb.add_finding(ids["first"], "Odd smell", severity="urgent")
    assert fb.update_finding(ids["sign"], severity="medium").severity == "medium"


def test_closing_findings_in_bulk(fb) -> None:
    ids = seed(fb)
    closed = fb.close_findings(site_id=ids["harbour"], on="2026-03-06")
    assert closed == [ids["leak"], ids["sign"]]
    assert fb.site(ids["harbour"]).open_findings == 0
    assert fb.open_findings() == [ids["stuck"]]
    assert fb.history()[0]["label"] == "close findings"


def test_open_findings_by_severity(fb) -> None:
    ids = seed(fb)
    assert fb.open_findings(severity="critical") == [ids["stuck"]]
    assert fb.open_findings(site_id=ids["harbour"]) == [ids["leak"], ids["sign"]]


def test_photos_belong_to_a_finding(fb) -> None:
    ids = seed(fb)
    assert [p.filename for p in fb.photos(ids["leak"])] == ["leak.jpg"]
    with pytest.raises(ValidationError):
        fb.attach_photo(ids["leak"], "notes.txt")
    fb.remove_finding(ids["leak"])
    assert fb.photos(ids["leak"]) == []


def test_tags_are_kept_sorted_without_repeats(fb) -> None:
    ids = seed(fb)
    assert fb.tag(ids["harbour"], "Coastal", "port") == ["coastal", "port"]
    assert fb.untag(ids["harbour"], "port") == ["coastal"]
    assert fb.site(ids["harbour"]).tags == ["coastal"]


def test_only_sites_assets_and_findings_have_tags(fb) -> None:
    ids = seed(fb)
    with pytest.raises(ValidationError):
        fb.tag(ids["first"], "late")


def test_tagged_and_counts(fb) -> None:
    ids = seed(fb)
    fb.tag(ids["leak"], "gas")
    assert fb.tagged("gas") == [ids["burner"], ids["leak"]]
    assert fb.tag_counts() == {"gas": 2, "plumbing": 1, "port": 1, "school": 1}


def test_retag_many_at_once(fb) -> None:
    ids = seed(fb)
    changed = fb.retag([ids["harbour"], ids["school"], ids["burner"]], add=["audit"],
                       remove=["gas"])
    assert sorted(changed) == sorted([ids["harbour"], ids["school"], ids["burner"]])
    assert fb.asset(ids["burner"]).tags == ["audit"]
    assert fb.tagged("audit") == [ids["harbour"], ids["school"], ids["burner"]]
    fb.undo()
    assert fb.tagged("audit") == []
