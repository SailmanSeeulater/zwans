import pytest
from conftest import clock, seed
from fieldbook import Fieldbook
from fieldbook.errors import ImportProblem, NothingToUndo
from fieldbook.io.csv_import import import_sites


def test_undo_takes_back_the_last_change(fb) -> None:
    ids = seed(fb)
    fb.update_site(ids["harbour"], name="Quay depot")
    assert fb.undo() == "update site"
    assert fb.site(ids["harbour"]).name == "Harbour depot"


def test_undo_brings_back_a_removed_site_with_everything(fb) -> None:
    ids = seed(fb)
    fb.remove_site(ids["harbour"])
    fb.undo()
    assert fb.site(ids["harbour"]).open_findings == 2
    assert [f.id for f in fb.findings(site_id=ids["harbour"])] == [ids["leak"], ids["sign"]]
    assert fb.photo(ids["photo"]).filename == "leak.jpg"
    assert fb.open_findings(site_id=ids["harbour"]) == [ids["leak"], ids["sign"]]


def test_undo_of_a_close_puts_the_figures_back(fb) -> None:
    ids = seed(fb)
    fb.close_finding(ids["leak"])
    fb.undo()
    assert fb.site(ids["harbour"]).open_findings == 2
    assert fb.finding(ids["leak"]).status == "open"


def test_nothing_to_undo(fb) -> None:
    with pytest.raises(NothingToUndo):
        fb.undo()


def test_undo_works_across_runs(path) -> None:
    fb = Fieldbook.open(path, clock=clock())
    site = fb.add_site("Depot")
    fb.update_site(site.id, name="Harbour depot")
    fb.save()
    again = Fieldbook.open(path, clock=clock())
    assert [entry["label"] for entry in again.history()] == ["update site", "add site"]
    again.undo()
    assert again.site(site.id).name == "Depot"


def test_a_failed_import_changes_nothing(fb) -> None:
    ids = seed(fb)
    text = "name,region\nNew depot,north\n,south\n"
    with pytest.raises(ImportProblem) as caught:
        import_sites(fb, text)
    assert caught.value.line == 3
    assert [s.id for s in fb.sites()] == [ids["harbour"], ids["school"]]
    assert fb.history()[0]["label"] != "import sites"


def test_settings_are_not_undone(fb) -> None:
    ids = seed(fb)
    fb.set_setting("report_title", "Weekly round")
    fb.update_site(ids["school"], region="east")
    fb.undo()
    assert fb.setting("report_title") == "Weekly round"
