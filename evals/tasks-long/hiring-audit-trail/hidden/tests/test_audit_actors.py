"""Who is acting: the default, open/memory, hl.actor, acting_as, and the fixed actors."""

import pytest
from conftest import clock, dump, last_op, seed
from hirelane import Hirelane
from hirelane.clock import FixedClock
from hirelane.errors import HirelaneError, ImportProblem
from hirelane.io.csv_import import import_candidates
from hirelane.jobs import run_auto_reject, run_reminders


def test_the_default_actor_is_unknown(hl) -> None:
    assert hl.actor == "unknown"
    hl.add_job("Analyst")
    assert hl.audit()[0].actor == "unknown"


def test_memory_and_open_take_an_actor(path) -> None:
    hl = Hirelane.memory(clock=clock(), actor="sam")
    hl.add_job("Analyst")
    assert (hl.actor, hl.audit()[0].actor) == ("sam", "sam")
    opened = Hirelane.open(path, clock=clock(), actor="kim")
    opened.add_job("Analyst")
    assert opened.audit()[0].actor == "kim"


def test_the_actor_can_be_assigned_and_is_stripped(hl) -> None:
    hl.actor = "  lee "
    assert hl.actor == "lee"
    hl.add_job("Analyst")
    assert hl.audit()[0].actor == "lee"


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_actor_is_refused(hl, blank) -> None:
    with pytest.raises(HirelaneError):
        Hirelane.memory(actor=blank)
    with pytest.raises(HirelaneError):
        hl.actor = blank
    with pytest.raises(HirelaneError):
        with hl.acting_as(blank):
            pass
    assert hl.actor == "unknown"


def test_acting_as_lasts_for_the_block(hl) -> None:
    hl.actor = "sam"
    with hl.acting_as("kim"):
        assert hl.actor == "kim"
        hl.add_job("Analyst")
    hl.add_job("Designer")
    with pytest.raises(HirelaneError):
        with hl.acting_as("lee"):
            hl.close_job("j9")
    assert hl.actor == "sam"
    assert [entry.actor for entry in hl.audit()] == ["kim", "sam"]


def test_each_entry_has_the_actor_of_its_operation(hl) -> None:
    ids = seed(hl)
    with hl.acting_as("kim"):
        hl.move(ids["alan_engineer"], "screen")
    hl.actor = "sam"
    hl.add_note(ids["alan"], "Good call")
    assert [entry.actor for entry in hl.audit()[-2:]] == ["kim", "sam"]
    assert [e.record_id for e in hl.audit(actor="kim")] == [ids["alan_engineer"]]


def test_an_import_is_made_by_the_file(hl, tmp_path) -> None:
    ids = seed(hl)
    hl.actor = "sam"
    folder = tmp_path / "incoming"
    folder.mkdir()
    source = folder / "people.csv"
    source.write_text(
        "name,email,tags,job\nEdsger,edsger@example.com,,j2\nGrace Hopper,grace@example.com,navy,\n",
        encoding="utf-8",
    )
    import_candidates(hl, source)
    entries = last_op(hl)
    assert [(e.record_type, e.record_id, e.change) for e in entries] == [
        ("candidate", ids["grace"], "updated"),
        ("candidate", "c4", "created"),
        ("application", "a4", "created"),
    ]
    assert {e.actor for e in entries} == {"import:people.csv"}
    assert {e.action for e in entries} == {"import"}
    assert hl.actor == "sam"
    hl.add_job("Designer")
    assert hl.audit()[-1].actor == "sam"


def test_a_failed_import_writes_nothing(hl, tmp_path) -> None:
    seed(hl)
    before = dump(hl)
    source = tmp_path / "bad.csv"
    source.write_text("name,salary_expectation\nNew,\nBad,lots\n", encoding="utf-8")
    hl.actor = "sam"
    with pytest.raises(ImportProblem):
        import_candidates(hl, source)
    assert dump(hl) == before
    assert hl.actor == "sam"


def test_the_stale_application_job_has_its_own_actor() -> None:
    clock = FixedClock("2026-03-01T09:00:00Z")
    hl = Hirelane.memory(clock=clock, actor="sam")
    job = hl.add_job("Analyst", openings=3)
    first = hl.apply(hl.add_candidate("Ada", emails=["ada@example.com"]).id, job.id)
    second = hl.apply(hl.add_candidate("Grace").id, job.id)
    clock.advance(days=31)
    run_auto_reject(hl)
    entries = last_op(hl)
    assert [e.record_id for e in entries] == [first.id, second.id]
    assert {e.actor for e in entries} == {"system:auto-reject"}
    assert {e.action for e in entries} == {"application.auto_reject"}
    assert entries[0].diff["reject_reason"] == ["", "stale"]
    assert hl.actor == "sam"
    assert hl.history()[0]["actor"] == "system:auto-reject"


def test_the_reminder_job_is_audited_but_not_undoable() -> None:
    clock = FixedClock("2026-03-01T09:00:00Z")
    hl = Hirelane.memory(clock=clock, actor="sam")
    job = hl.add_job("Analyst")
    application = hl.apply(hl.add_candidate("Ada", emails=["ada@example.com"]).id, job.id)
    soon = hl.schedule_interview(application.id, "2026-03-02T08:00:00Z", "kim")
    later = hl.schedule_interview(application.id, "2026-03-02T09:00:00Z", "lee")
    steps = len(hl.history())
    assert run_reminders(hl) == [soon.id, later.id]
    entries = last_op(hl)
    assert [(e.record_id, e.change) for e in entries] == [(soon.id, "updated"), (later.id, "updated")]
    assert {e.actor for e in entries} == {"system:reminders"}
    assert {e.action for e in entries} == {"interview.remind"}
    assert entries[0].diff == {"reminded_at": [None, "2026-03-01T09:00:00Z"]}
    assert len({e.op for e in entries}) == 1
    assert len(hl.history()) == steps
    assert hl.actor == "sam"
    before = dump(hl)
    run_reminders(hl)
    assert dump(hl) == before


def test_the_undo_history_shows_who_made_each_step(hl) -> None:
    ids = seed(hl)
    with hl.acting_as("kim"):
        hl.move(ids["alan_engineer"], "screen")
    hl.actor = "sam"
    hl.tag(ids["alan"], "maths")
    history = hl.history()
    assert [(h["label"], h["actor"]) for h in history[:3]] == [
        ("tag", "sam"),
        ("move", "kim"),
        ("add note", "unknown"),
    ]


def test_old_undo_steps_show_unknown(v2_file) -> None:
    hl = Hirelane.open(v2_file, clock=clock(), actor="sam")
    assert hl.history()[0]["actor"] == "unknown"
    assert hl.history()[0]["label"] == "move"
