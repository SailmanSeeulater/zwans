"""The counter: one per operation that changes synced data, never for anything else."""

import pytest
from conftest import replicas, seed
from fieldbook import sync
from fieldbook.errors import ImportProblem, ValidationError
from fieldbook.io.csv_import import import_assets, import_sites


def test_the_readme_example(fb) -> None:
    assert fb.counter == 0
    site = fb.add_site("Depot")
    assert fb.counter == 1
    fb.tag(site.id, "port")
    assert fb.counter == 2
    fb.update_site(site.id, name="Depot")
    assert fb.counter == 2
    import_sites(fb, "name\n" + "".join(f"Site {n}\n" for n in range(30)))
    assert fb.counter == 3
    fb.remove_site(site.id)
    assert fb.counter == 4


def test_one_operation_counts_once_however_much_it_changes(fb) -> None:
    ids = seed(fb)
    start = fb.counter
    fb.remove_site(ids["harbour"])  # site, asset, inspection, two findings, a photo
    assert fb.counter == start + 1
    fb.retag([ids["school"], ids["door"], ids["stuck"]], add=["audit"])
    assert fb.counter == start + 2
    fb.close_findings()
    assert fb.counter == start + 3
    fb.answer_all(ids["second"], {"closes": "yes", "seal": "no"})
    assert fb.counter == start + 4


def test_nested_operations_count_once(fb) -> None:
    with fb.operation("two sites"):
        fb.add_site("One")
        fb.add_site("Two")
    assert fb.counter == 1


def test_seeding_counts_each_call(fb) -> None:
    seed(fb)
    assert fb.counter == 16


def test_changes_that_change_nothing_dont_count(fb) -> None:
    ids = seed(fb)
    start = fb.counter
    fb.update_site(ids["harbour"], name="Harbour depot", region="north")
    fb.tag(ids["harbour"], "port")
    fb.untag(ids["harbour"], "nothing")
    fb.answer(ids["first"], "valve", "yes")
    fb.assign(ids["first"], ids["kim"])
    fb.reschedule(ids["first"], "2026-03-02")
    fb.close_findings(site_id=ids["school"], severity="low")
    fb.retag([ids["harbour"]], add=["port"])
    import_sites(fb, f"id,name\n{ids['harbour']},Harbour depot\n")
    assert fb.counter == start


def test_settings_dont_count(fb) -> None:
    ids = seed(fb)
    start = fb.counter
    fb.set_setting("report_title", "Weekly round")
    fb.set_setting("default_inspector", ids["ola"])
    assert fb.counter == start


def test_failed_operations_dont_count(fb) -> None:
    ids = seed(fb)
    start = fb.counter
    with pytest.raises(ValidationError):
        fb.add_site(" ")
    fb.close_finding(ids["stuck"])
    with pytest.raises(ValidationError):
        fb.close_finding(ids["stuck"])
    after_close = fb.counter
    assert after_close == start + 1
    with pytest.raises(ImportProblem):
        import_sites(fb, "name,region\nGood,north\n,south\n")
    with pytest.raises(ImportProblem):
        import_assets(fb, "site,name\nnowhere,Pump\n")
    with pytest.raises(ValidationError):
        with fb.operation("half"):
            fb.add_site("Half")
            fb.add_site("")
    assert fb.counter == after_close
    assert [s.name for s in fb.sites()] == ["Harbour depot", "Hill school"]


def test_undo_leaves_the_counter_alone(fb) -> None:
    ids = seed(fb)
    fb.update_site(ids["harbour"], name="Quay depot")
    counter = fb.counter
    fb.undo()
    fb.undo()
    assert fb.counter == counter


def test_figures_alone_dont_count(fb) -> None:
    ids = seed(fb)
    start = fb.counter
    fb.complete_inspection(ids["second"], on="2026-03-05")  # also moves last_inspected
    assert fb.counter == start + 1


def test_sync_takes_the_larger_counter(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    base = a.counter
    a.add_site("One")
    a.add_site("Two")
    a.add_site("Three")
    b.update_site(ids["school"], region="east")
    sync(a, b)
    assert a.counter == b.counter == base + 3
    b.add_site("Four")
    assert b.counter == base + 4


def test_receiving_nothing_still_takes_the_larger_counter(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.update_site(ids["school"], region="east")
    a.update_site(ids["school"], region="west")
    assert sync(b, a) == (1, 0)
    assert b.counter == a.counter
