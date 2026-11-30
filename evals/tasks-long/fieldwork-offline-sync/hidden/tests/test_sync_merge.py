"""How a sync merges two replicas: copies, newer stamps, tags, answers, deletes, orphans."""

import shutil

import pytest
from conftest import clock, replicas, synced_state
from fieldbook import Fieldbook, sync
from fieldbook.errors import NotFound, NothingToUndo, SyncError


def found(fb, text):
    return [(hit.kind, hit.id) for hit in fb.search(text)]


def test_records_made_on_one_side_are_copied(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    site = b.add_site("Pier", region="west", tags=["port"])
    asset = b.add_asset(site.id, "Crane", kind="crane", serial="CR-1")
    inspection = b.schedule(site.id, ids["boiler"], asset_id=asset.id, scheduled="2026-03-08")
    b.answer(inspection.id, "valve", "no")
    finding = b.add_finding(inspection.id, "Valve stuck", severity="high")
    photo = b.attach_photo(finding.id, "valve.jpg", size_bytes=10)
    assert sync(a, b) == (5, 0)
    assert a.site(site.id).tags == ["port"]
    assert a.asset(asset.id).serial == "CR-1"
    assert a.inspection(inspection.id).answers == {"valve": "no"}
    assert a.finding(finding.id).site_id == site.id
    assert a.photo(photo.id).filename == "valve.jpg"
    assert synced_state(a) == synced_state(b)


def test_syncing_again_changes_nothing(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.update_site(ids["harbour"], name="Quay depot")
    b.tag(ids["school"], "audit")
    assert sync(a, b) == (1, 1)
    counter = a.counter
    state = synced_state(a)
    assert sync(a, b) == (0, 0)
    assert sync(b, a) == (0, 0)
    assert a.counter == b.counter == counter
    assert synced_state(a) == synced_state(b) == state


def test_the_newer_stamp_wins(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.update_site(ids["harbour"], name="A once")
    b.update_site(ids["harbour"], name="B once")
    b.update_site(ids["harbour"], name="B twice")
    sync(a, b)
    assert a.site(ids["harbour"]).name == b.site(ids["harbour"]).name == "B twice"
    a.update_site(ids["school"], name="A once")
    a.update_site(ids["school"], name="A twice")
    b.update_site(ids["school"], name="B once")
    sync(b, a)
    assert a.site(ids["school"]).name == b.site(ids["school"]).name == "A twice"


def test_a_tie_goes_to_the_greater_replica_id(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.update_site(ids["harbour"], name="From tab1")
    b.update_site(ids["harbour"], name="From tab2")
    sync(a, b)
    assert a.site(ids["harbour"]).name == "From tab2"


def test_replica_ids_compare_as_plain_strings(tmp_path) -> None:
    a, b, ids = replicas(tmp_path, names=("tab9", "tab10"))
    a.update_finding(ids["stuck"], severity="high")
    b.update_finding(ids["stuck"], severity="low")
    sync(b, a)
    assert a.finding(ids["stuck"]).severity == b.finding(ids["stuck"]).severity == "high"


def test_changes_to_different_fields_are_all_kept(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.update_site(ids["harbour"], region="east")
    b.update_site(ids["harbour"], address="9 Pier Road", notes="Gate code 1234")
    b.update_site(ids["harbour"], notes="Gate code 4321")
    sync(a, b)
    site = a.site(ids["harbour"])
    assert (site.region, site.address, site.notes) == ("east", "9 Pier Road", "Gate code 4321")
    assert synced_state(a) == synced_state(b)


def test_an_edit_after_a_sync_beats_older_ones(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    for n in range(3):
        b.update_site(ids["school"], name=f"B {n}")
    sync(a, b)
    a.update_site(ids["school"], name="A after the sync")
    sync(a, b)
    assert b.site(ids["school"]).name == "A after the sync"


def test_tags_added_on_both_sides_are_all_kept(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.tag(ids["harbour"], "coastal")
    b.tag(ids["harbour"], "audit")
    b.tag(ids["leak"], "urgent")
    a.tag(ids["leak"], "gas")
    sync(a, b)
    assert a.site(ids["harbour"]).tags == b.site(ids["harbour"]).tags == [
        "audit",
        "coastal",
        "port",
    ]
    assert a.finding(ids["leak"]).tags == ["gas", "plumbing", "urgent"]


def test_a_removal_newer_than_the_add_removes_the_tag(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.untag(ids["harbour"], "port")
    b.tag(ids["harbour"], "audit")
    sync(a, b)
    assert a.site(ids["harbour"]).tags == b.site(ids["harbour"]).tags == ["audit"]


def test_an_add_newer_than_the_removal_keeps_the_tag(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.untag(ids["burner"], "gas")
    b.untag(ids["burner"], "gas")
    b.update_asset(ids["burner"], kind="water heater")
    b.tag(ids["burner"], "gas")
    sync(a, b)
    assert a.asset(ids["burner"]).tags == ["gas"]
    assert a.asset(ids["burner"]).kind == "water heater"


def test_an_add_and_a_removal_with_the_same_counter_keep_the_tag(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    b.untag(ids["harbour"], "port")
    b.tag(ids["harbour"], "port")  # added again at base + 2
    a.update_site(ids["harbour"], region="east")
    a.untag(ids["harbour"], "port")  # removed at base + 2
    assert a.counter == b.counter
    sync(a, b)
    assert a.site(ids["harbour"]).tags == b.site(ids["harbour"]).tags == ["port"]


def test_answers_to_different_questions_are_all_kept(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.answer(ids["second"], "closes", "yes")
    b.answer(ids["second"], "seal", "no")
    sync(a, b)
    for fb in (a, b):
        inspection = fb.inspection(ids["second"])
        assert inspection.answers == {"closes": "yes", "seal": "no"}
        assert inspection.score == 50


def test_answers_to_the_same_question_go_by_stamp(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.answer(ids["first"], "leaks", "yes")
    b.answer(ids["first"], "valve", None)  # cleared on tab2
    b.answer(ids["first"], "leaks", "n/a")
    sync(b, a)
    answers = a.inspection(ids["first"]).answers
    assert answers == {"leaks": "n/a", "signage": "yes", "pressure": 2.4}
    assert a.inspection(ids["first"]).score == b.inspection(ids["first"]).score == 100


def test_a_delete_wins_over_newer_edits(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.remove_site(ids["school"])
    for n in range(3):
        b.update_site(ids["school"], name=f"B {n}")
    b.update_finding(ids["stuck"], severity="low")
    assert sync(a, b) == (0, 4)  # site, asset, inspection, finding
    for fb in (a, b):
        with pytest.raises(NotFound):
            fb.site(ids["school"])
        assert [s.id for s in fb.sites()] == [ids["harbour"]]
        assert [i.id for i in fb.inspections()] == [ids["first"]]
        assert ids["stuck"] not in [f.id for f in fb.findings()]


def test_a_delete_on_the_second_replica_wins_too(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    b.remove_finding(ids["sign"])
    a.update_finding(ids["sign"], title="Exit sign missing")
    a.update_finding(ids["sign"], severity="high")
    sync(a, b)
    for fb in (a, b):
        assert [f.id for f in fb.findings(site_id=ids["harbour"])] == [ids["leak"]]
        assert fb.site(ids["harbour"]).open_findings == 1


def test_records_whose_parent_is_gone_are_deleted(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.remove_site(ids["harbour"])
    asset = b.add_asset(ids["harbour"], "Second boiler")
    finding = b.add_finding(ids["first"], "Rust on the casing", severity="low")
    photo = b.attach_photo(ids["leak"], "close-up.jpg")
    later = b.attach_photo(finding.id, "rust.jpg")
    counter = max(a.counter, b.counter)
    sync(a, b)
    assert a.counter == b.counter == counter
    for fb in (a, b):
        assert [s.id for s in fb.sites()] == [ids["school"]]
        assert [x.id for x in fb.assets()] == [ids["door"]]
        assert [f.id for f in fb.findings()] == [ids["stuck"]]
        for gone in (photo.id, later.id, ids["photo"]):
            with pytest.raises(NotFound):
                fb.photo(gone)
        with pytest.raises(NotFound):
            fb.asset(asset.id)
    assert synced_state(a) == synced_state(b)


def test_an_inspection_whose_template_is_gone_is_deleted(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    lifts = a.add_template("Lifts", ["brakes: Brakes work"])
    sync(a, b)
    a.remove_template(lifts.id)
    inspection = b.schedule(ids["school"], lifts.id)
    b.add_finding(inspection.id, "Brakes worn", severity="high")
    assert sync(a, b) == (0, 3)
    for fb in (a, b):
        assert [i.id for i in fb.inspections()] == [ids["first"], ids["second"]]
        assert [t.id for t in fb.templates()] == [ids["boiler"], ids["doors"]]
        assert len(fb.findings()) == 3


def test_figures_are_worked_out_after_a_sync(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.close_finding(ids["leak"], on="2026-03-05")
    b.close_finding(ids["sign"], on="2026-03-06")
    a.complete_inspection(ids["second"], on="2026-03-07")
    b.reopen_inspection(ids["first"])
    b.complete_inspection(ids["first"], on="2026-03-09")
    sync(a, b)
    for fb in (a, b):
        harbour = fb.site(ids["harbour"])
        assert (harbour.open_findings, harbour.last_inspected) == (0, "2026-03-09")
        school = fb.site(ids["school"])
        assert (school.open_findings, school.last_inspected) == (1, "2026-03-07")


def test_search_sees_what_a_sync_brought(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    pier = b.add_site("Pier warehouse")
    b.update_site(ids["harbour"], name="Quay depot")
    a.remove_finding(ids["sign"])
    sync(a, b)
    assert found(a, "pier") == [("site", pier.id)]
    assert found(a, "quay") == [("site", ids["harbour"]), ("asset", ids["burner"])]
    assert found(a, "harbour") == []
    assert found(b, "faded") == []


def test_the_open_findings_index_after_a_sync(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    new = b.add_finding(ids["first"], "Gas smell", severity="critical")
    a.close_finding(ids["stuck"])
    sync(a, b)
    for fb in (a, b):
        assert fb.open_findings(severity="critical") == [new.id]
        assert fb.open_findings(site_id=ids["school"]) == []


def test_the_order_of_the_replicas_makes_no_difference(tmp_path) -> None:
    (tmp_path / "x").mkdir()
    a, b, ids = replicas(tmp_path / "x")
    a.update_site(ids["harbour"], name="A")
    a.untag(ids["harbour"], "port")
    a.remove_finding(ids["sign"])
    a.answer(ids["second"], "closes", "no")
    b.update_site(ids["harbour"], name="B", region="east")
    b.tag(ids["harbour"], "port", "audit")
    b.update_finding(ids["sign"], severity="high")
    b.answer(ids["second"], "closes", "yes")
    b.add_site("Pier")
    a.save()
    b.save()
    other = tmp_path / "y"
    shutil.copytree(tmp_path / "x", other)
    a2 = Fieldbook.open(other / "tab1.json", clock=clock())
    b2 = Fieldbook.open(other / "tab2.json", clock=clock())
    first = sync(a, b)
    second = sync(b2, a2)
    assert first == (second[1], second[0])
    assert synced_state(a) == synced_state(b) == synced_state(a2) == synced_state(b2)
    assert a.counter == a2.counter


def test_a_replica_cant_sync_with_itself_or_its_twin(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.update_site(ids["harbour"], name="Quay depot")
    with pytest.raises(SyncError):
        sync(a, a)
    a.save()
    twin = Fieldbook.open(tmp_path / "tab1.json", clock=clock())
    twin.update_site(ids["school"], name="Valley school")
    counter = a.counter
    with pytest.raises(SyncError):
        sync(a, twin)
    assert a.counter == counter
    assert a.site(ids["school"]).name == "Hill school"
    assert a.undo() == "update site"  # the refused sync didn't clear the history


def test_three_replicas_agree(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    c = a.clone(tmp_path / "tab3.json", "tab3")
    a.update_site(ids["harbour"], name="A")
    b.tag(ids["harbour"], "b")
    c.tag(ids["harbour"], "c")
    c.update_site(ids["harbour"], region="c")
    c.add_site("From c")
    sync(a, b)
    sync(b, c)
    sync(c, a)
    sync(a, b)
    assert synced_state(a) == synced_state(b) == synced_state(c)
    site = c.site(ids["harbour"])
    assert (site.name, site.region, site.tags) == ("A", "c", ["b", "c", "port"])


def test_inspectors_and_templates_sync(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    eve = b.add_inspector("Eve Lind", "eve@fieldwork.example")
    b.deactivate_inspector(ids["kim"])
    a.rename_template(ids["doors"], "Fire doors and exits")
    a.add_question(ids["doors"], "sign: Exit sign lit")
    sync(a, b)
    assert a.inspector(eve.id).name == "Eve Lind"
    assert a.inspector(ids["kim"]).active is False
    template = b.template(ids["doors"])
    assert template.name == "Fire doors and exits"
    assert [q.key for q in template.questions] == ["closes", "seal", "sign"]


def test_settings_stay_on_their_tablet(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.set_setting("report_title", "Tablet one")
    b.set_setting("home_region", "south")
    sync(a, b)
    assert b.setting("report_title") == "Inspection report"
    assert a.setting("home_region") is None


def test_a_sync_clears_both_undo_histories(tmp_path) -> None:
    a, b, ids = replicas(tmp_path)
    a.update_site(ids["harbour"], name="A")
    b.update_site(ids["school"], name="B")
    sync(a, b)
    for fb in (a, b):
        assert fb.history() == []
        with pytest.raises(NothingToUndo):
            fb.undo()
    a.update_site(ids["harbour"], name="A again")
    assert a.undo() == "update site"
    assert a.site(ids["harbour"]).name == "A"
