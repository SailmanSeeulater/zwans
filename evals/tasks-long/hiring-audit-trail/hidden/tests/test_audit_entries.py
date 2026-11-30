"""The shape of entries: seq and op numbers, times, diffs, and what writes nothing."""

import pytest
from conftest import dump, last_op, seed
from hirelane.audit import AuditEntry
from hirelane.clock import FixedClock
from hirelane.errors import Conflict, HirelaneError
from hirelane.hirelane import Hirelane

FIELDS = {
    "seq",
    "op",
    "at",
    "actor",
    "action",
    "record_type",
    "record_id",
    "candidate",
    "change",
    "diff",
}


def test_a_new_trail_is_empty(hl) -> None:
    assert hl.audit() == []


def test_entries_are_audit_entries_with_every_field(hl) -> None:
    seed(hl)
    for entry in hl.audit():
        assert isinstance(entry, AuditEntry)
        assert set(entry.to_dict()) == FIELDS
        assert entry.to_dict()["seq"] == entry.seq


def test_seq_counts_every_entry_and_op_every_operation(hl) -> None:
    seed(hl)
    trail = hl.audit()
    assert [entry.seq for entry in trail] == list(range(1, len(trail) + 1))
    ops = [entry.op for entry in trail]
    assert ops[0] == 1
    assert all(later - earlier in (0, 1) for earlier, later in zip(ops, ops[1:], strict=False))
    # seed makes 2 jobs, 3 candidates, 3 applications, a move, an interview and a note
    assert ops[-1] == 11


def test_one_operation_shares_its_time_actor_and_action(hl) -> None:
    ids = seed(hl)
    hl.reject(ids["ada_analyst"])
    entries = last_op(hl)
    assert len(entries) == 2
    assert len({(e.at, e.actor, e.action, e.op) for e in entries}) == 1


def test_at_is_when_the_operation_happened() -> None:
    clock = FixedClock("2026-04-01T08:00:00Z")
    hl = Hirelane.memory(clock=clock)
    hl.add_job("Analyst")
    clock.advance(hours=3)
    hl.add_candidate("Ada")
    assert [entry.at for entry in hl.audit()] == ["2026-04-01T08:00:00Z", "2026-04-01T11:00:00Z"]


def test_an_update_lists_only_the_fields_that_changed(hl) -> None:
    ids = seed(hl)
    hl.update_candidate(ids["grace"], name="Grace B. Hopper", source="linkedin")
    (entry,) = last_op(hl)
    assert entry.change == "updated"
    assert entry.diff == {"name": ["Grace Hopper", "Grace B. Hopper"]}


def test_a_move_lists_the_stage_and_the_history(hl) -> None:
    ids = seed(hl)
    before = hl.application(ids["alan_engineer"]).history
    hl.move(ids["alan_engineer"], "screen")
    (entry,) = last_op(hl)
    assert set(entry.diff) == {"stage", "history"}
    assert entry.diff["stage"] == ["applied", "screen"]
    assert entry.diff["history"] == [before, hl.application(ids["alan_engineer"]).history]


def test_a_created_record_lists_its_values_with_null_before(hl) -> None:
    hl.add_candidate("Ada Lovelace", emails=["ada@example.com"], source="meetup", tags=["python"])
    (entry,) = hl.audit()
    assert (entry.record_type, entry.record_id, entry.change) == ("candidate", "c1", "created")
    assert entry.candidate == "c1"
    assert entry.diff["name"] == [None, "Ada Lovelace"]
    assert entry.diff["emails"] == [None, ["ada@example.com"]]
    assert entry.diff["tags"] == [None, ["python"]]
    assert entry.diff["status"] == [None, "active"]
    assert "id" not in entry.diff
    assert "birth_date" not in entry.diff  # null on both sides
    assert "salary_expectation" not in entry.diff


def test_a_deleted_record_lists_its_values_with_null_after(hl) -> None:
    ids = seed(hl)
    hl.delete_note("n1")
    (entry,) = last_op(hl)
    assert entry.change == "deleted"
    assert entry.candidate == ids["ada"]
    assert entry.diff["text"] == ["Met at the PyData meetup", None]
    assert entry.diff["candidate_id"] == [ids["ada"], None]
    assert "edited_at" not in entry.diff


def test_a_merge_lists_the_merged_fields(hl) -> None:
    ids = seed(hl)
    hl.submit_scorecard(ids["interview"], "kim", 2, "no", "Slow start")
    hl.submit_scorecard(ids["interview"], "kim", 3, "yes", "Strong finish")
    hl.merge_scorecards("s1", "s2")
    kept, gone = last_op(hl)
    assert kept.diff == {
        "rating": [2, 3],
        "recommendation": ["no", "yes"],
        "comments": ["Slow start", "Slow start\nStrong finish"],
    }
    assert gone.change == "deleted" and gone.diff["rating"] == [3, None]


@pytest.mark.parametrize(
    "change",
    [
        lambda hl, ids: hl.update_candidate(ids["grace"], name="Grace Hopper"),
        lambda hl, ids: hl.update_job(ids["engineer"], title="Backend Engineer"),
        lambda hl, ids: hl.tag(ids["ada"], "python"),
        lambda hl, ids: hl.untag(ids["grace"], "python"),
        lambda hl, ids: hl.move(ids["grace_engineer"], "screen"),
        lambda hl, ids: hl.bulk_tag([ids["ada"]], "python"),
    ],
    ids=["same name", "same title", "tag it has", "tag it lacks", "same stage", "bulk"],
)
def test_an_operation_that_changes_nothing_writes_nothing(hl, change) -> None:
    ids = seed(hl)
    before = dump(hl)
    change(hl, ids)
    assert dump(hl) == before


def test_a_failed_operation_writes_nothing(hl) -> None:
    ids = seed(hl)
    before = dump(hl)
    with pytest.raises(Conflict):
        hl.update_candidate(ids["grace"], name="Grace B.", emails=["ada@example.com"])
    with pytest.raises(HirelaneError):
        hl.bulk_reject([ids["grace_engineer"], ids["alan_engineer"], "a99"])
    with pytest.raises(HirelaneError):
        hl.move(ids["alan_engineer"], "hired")
    assert dump(hl) == before
    hl.move(ids["alan_engineer"], "screen")
    assert hl.audit()[-1].op == before[-1]["op"] + 1


def test_the_outbox_is_not_audited(hl) -> None:
    ids = seed(hl)
    hl.reject(ids["alan_engineer"])
    assert len(hl.outbox()) >= 1
    assert {entry.record_type for entry in hl.audit()} <= {
        "job",
        "candidate",
        "application",
        "interview",
        "scorecard",
        "offer",
        "note",
        "referral",
    }
    before = dump(hl)
    from hirelane.jobs import deliver

    deliver(hl, lambda message: None)
    assert dump(hl) == before
