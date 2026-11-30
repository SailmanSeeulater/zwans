import json

import pytest
from conftest import clock, seed
from fieldbook import Fieldbook
from fieldbook.errors import StoreError


def test_save_and_reopen_keeps_everything(path) -> None:
    fb = Fieldbook.open(path, clock=clock())
    ids = seed(fb)
    fb.save()
    again = Fieldbook.open(path)
    assert again.site(ids["harbour"]) == fb.site(ids["harbour"])
    assert again.inspection(ids["first"]) == fb.inspection(ids["first"])
    assert again.finding(ids["stuck"]) == fb.finding(ids["stuck"])
    assert again.open_findings() == fb.open_findings()


def test_the_file_is_versioned_json(path) -> None:
    fb = Fieldbook.open(path, clock=clock())
    fb.add_site("Depot")
    fb.save()
    document = json.loads(path.read_text("utf-8"))
    assert document["format"] == "fieldbook"
    assert document["version"] == 3
    assert list(document["tables"]["sites"]) == ["s1.main"]


def test_a_version_1_file_opens(v1_file) -> None:
    fb = Fieldbook.open(v1_file)
    assert [s.id for s in fb.sites()] == ["s1", "s2", "s4"]
    assert fb.site("s1").tags == ["port"]
    assert [f.id for f in fb.findings(site_id="s1")] == ["f1", "f2"]
    assert fb.finding("f3").status == "closed"
    assert [i.name for i in fb.inspectors()] == ["Kim Novak", "Ola Berg"]
    assert fb.inspection("i1").inspector_id == "u1"


def test_old_files_get_their_figures_worked_out(v1_file) -> None:
    fb = Fieldbook.open(v1_file)
    assert fb.site("s1").open_findings == 2
    assert fb.site("s1").last_inspected == "2025-10-07"
    assert fb.inspection("i1").score == 67
    assert fb.search("leak")[0].id == "f1"


def test_a_version_2_file_opens_and_new_ids_follow_on(v2_file) -> None:
    fb = Fieldbook.open(v2_file)
    assert fb.site("s4").name == "Hill school"
    assert fb.add_site("New depot").id == "s5.main"


def test_an_old_file_is_saved_in_the_current_format(v1_file) -> None:
    fb = Fieldbook.open(v1_file)
    fb.save()
    document = json.loads(v1_file.read_text("utf-8"))
    assert document["version"] == 3
    assert "f1" in document["tables"]["findings"]


def test_a_file_from_a_newer_version_is_refused(path) -> None:
    path.write_text(json.dumps({"format": "fieldbook", "version": 99}), "utf-8")
    with pytest.raises(StoreError):
        Fieldbook.open(path)


def test_settings_are_saved(path) -> None:
    fb = Fieldbook.open(path, clock=clock())
    fb.set_setting("home_region", "north")
    fb.save()
    assert Fieldbook.open(path).setting("home_region") == "north"
