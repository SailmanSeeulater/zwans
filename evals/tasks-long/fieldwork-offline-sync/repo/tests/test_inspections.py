import pytest
from conftest import seed
from fieldbook.errors import InUse, ValidationError


def test_templates_take_questions_in_two_forms(fb) -> None:
    template = fb.add_template(
        "Boiler room",
        ["valve: Safety valve works", {"key": "temp", "text": "Temperature", "kind": "number"}],
    )
    assert [(q.key, q.kind) for q in template.questions] == [("valve", "yesno"),
                                                             ("temp", "number")]


def test_template_names_are_unique(fb) -> None:
    fb.add_template("Boiler room", ["valve: Valve"])
    with pytest.raises(ValidationError):
        fb.add_template("boiler ROOM", ["valve: Valve"])


def test_a_template_in_use_cant_be_removed(fb) -> None:
    ids = seed(fb)
    with pytest.raises(InUse):
        fb.remove_template(ids["boiler"])
    unused = fb.add_template("Lifts", ["brakes: Brakes work"])
    fb.remove_template(unused.id)
    assert [t.id for t in fb.templates()] == [ids["boiler"], ids["doors"]]


def test_answers_are_checked_against_their_question(fb) -> None:
    ids = seed(fb)
    with pytest.raises(ValidationError):
        fb.answer(ids["second"], "closes", "maybe")
    with pytest.raises(ValidationError):
        fb.answer(ids["second"], "nope", "yes")
    with pytest.raises(ValidationError):
        fb.answer(ids["first"], "pressure", "high")
    inspection = fb.answer(ids["first"], "pressure", "2.5")
    assert inspection.answers["pressure"] == 2.5


def test_the_score_counts_yes_among_yes_and_no(fb) -> None:
    ids = seed(fb)
    assert fb.inspection(ids["first"]).score == 67  # 2 of 3, rounded half up
    assert fb.inspection(ids["second"]).score is None
    fb.answer_all(ids["second"], {"closes": "no", "seal": "n/a"})
    assert fb.inspection(ids["second"]).score == 0
    fb.answer(ids["second"], "seal", "yes")
    assert fb.inspection(ids["second"]).score == 50


def test_clearing_an_answer(fb) -> None:
    ids = seed(fb)
    inspection = fb.answer(ids["first"], "leaks", None)
    assert "leaks" not in inspection.answers
    assert inspection.score == 100


def test_completing_sets_the_site_last_inspected(fb) -> None:
    ids = seed(fb)
    assert fb.site(ids["harbour"]).last_inspected == "2026-03-02"
    assert fb.site(ids["school"]).last_inspected is None
    fb.complete_inspection(ids["second"], on="2026-03-05")
    assert fb.site(ids["school"]).last_inspected == "2026-03-05"
    fb.reopen_inspection(ids["second"])
    assert fb.site(ids["school"]).last_inspected is None


def test_only_planned_inspections_complete(fb) -> None:
    ids = seed(fb)
    with pytest.raises(ValidationError):
        fb.complete_inspection(ids["first"])
    fb.cancel_inspection(ids["second"])
    with pytest.raises(ValidationError):
        fb.complete_inspection(ids["second"])


def test_the_default_inspector_is_used(fb) -> None:
    ids = seed(fb)
    fb.set_setting("default_inspector", ids["ola"])
    inspection = fb.schedule(ids["harbour"], ids["boiler"])
    assert inspection.inspector_id == ids["ola"]


def test_an_asset_must_be_at_the_site(fb) -> None:
    ids = seed(fb)
    with pytest.raises(ValidationError):
        fb.schedule(ids["harbour"], ids["boiler"], asset_id=ids["door"])


def test_due_and_overdue(fb) -> None:
    ids = seed(fb)
    late = fb.schedule(ids["harbour"], ids["boiler"], scheduled="2026-02-20")
    due = fb.due(on="2026-03-04")
    assert [item.inspection.id for item in due] == [late.id, ids["second"]]
    assert [item.days_late for item in due] == [12, 0]
    assert [item.inspection.id for item in fb.overdue(on="2026-03-04")] == [late.id]


def test_assigning_and_rescheduling(fb) -> None:
    ids = seed(fb)
    fb.assign(ids["second"], ids["kim"])
    fb.reschedule(ids["second"], "2026-03-10")
    inspection = fb.inspection(ids["second"])
    assert (inspection.inspector_id, inspection.scheduled) == (ids["kim"], "2026-03-10")
