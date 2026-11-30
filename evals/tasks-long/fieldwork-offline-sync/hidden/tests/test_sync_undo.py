"""Undo between syncs: as if the operation never happened, except for the counter."""

import pytest
from conftest import clock, replicas, synced_state
from fieldbook import Fieldbook, sync
from fieldbook.errors import NotFound, NothingToUndo


def test_an_undone_edit_is_not_synced(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.update_site(ids["harbour"], name="Quay depot")
    counter = a.counter
    a.undo()
    assert a.counter == counter
    assert sync(a, b) == (0, 0)
    assert b.site(ids["harbour"]).name == "Harbour depot"


def test_undo_puts_the_stamps_back(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    b.update_site(ids["harbour"], name="From tab2, undone")  # stamp (base + 1, tab2) ...
    b.undo()  # ... taken back with the name
    a.update_site(ids["harbour"], name="From tab1")  # stamp (base + 1, tab1)
    sync(a, b)
    assert b.site(ids["harbour"]).name == "From tab1"


def test_undo_puts_tag_counters_back(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    b.update_site(ids["school"], region="east")
    b.untag(ids["harbour"], "port")  # removal at base + 2 ...
    b.undo()  # ... taken back
    a.update_site(ids["school"], notes="x")
    a.tag(ids["harbour"], "audit")
    sync(a, b)
    assert b.site(ids["harbour"]).tags == ["audit", "port"]


def test_an_undone_delete_is_not_synced(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.remove_site(ids["school"])
    a.undo()
    b.update_site(ids["school"], name="Valley school")
    sync(a, b)
    assert a.site(ids["school"]).name == "Valley school"
    assert [f.id for f in b.findings(site_id=ids["school"])] == [ids["stuck"]]


def test_an_undone_create_is_not_synced(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    site = a.add_site("Pier")
    a.undo()
    assert sync(a, b) == (0, 0)
    with pytest.raises(NotFound):
        b.site(site.id)


def test_a_failed_operation_leaves_nothing_to_sync(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    with pytest.raises(ValueError), a.operation("half"):
        a.update_site(ids["harbour"], name="Half done")
        raise ValueError("stop")
    assert sync(a, b) == (0, 0)
    assert b.site(ids["harbour"]).name == "Harbour depot"


def test_undo_after_reopening_still_puts_the_stamps_back(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    b.update_finding(ids["stuck"], severity="low")
    b.save()
    b = Fieldbook.open(tmp_path / "tab2.json", clock=clock())
    b.undo()
    a.update_finding(ids["stuck"], severity="high")
    sync(a, b)
    assert b.finding(ids["stuck"]).severity == "high"


def test_undo_doesnt_reach_past_a_sync_or_a_clone(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    with pytest.raises(NothingToUndo):
        a.undo()
    a.update_site(ids["harbour"], name="One")
    sync(a, b)
    with pytest.raises(NothingToUndo):
        a.undo()
    with pytest.raises(NothingToUndo):
        b.undo()
    assert synced_state(a) == synced_state(b)
