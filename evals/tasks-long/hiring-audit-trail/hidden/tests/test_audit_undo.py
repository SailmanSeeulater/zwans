"""Undo is audited like any other operation and never touches earlier entries."""

import pytest
from conftest import dump, last_op, seed, summary
from hirelane.errors import NothingToUndo


def test_undoing_a_creation_writes_a_deletion(hl) -> None:
    seed(hl)
    hl.add_candidate("Edsger Dijkstra", emails=["edsger@example.com"])
    hl.undo()
    (entry,) = last_op(hl)
    assert (entry.action, entry.record_id, entry.change) == ("undo", "c4", "deleted")
    assert entry.candidate == "c4"
    assert entry.diff["name"] == ["Edsger Dijkstra", None]


def test_undoing_a_deletion_writes_a_creation(hl) -> None:
    ids = seed(hl)
    hl.delete_note("n1")
    hl.undo()
    (entry,) = last_op(hl)
    assert (entry.record_id, entry.change, entry.candidate) == ("n1", "created", ids["ada"])
    assert entry.diff["text"] == [None, "Met at the PyData meetup"]


def test_undoing_side_effects_writes_one_entry_per_record(hl) -> None:
    ids = seed(hl)
    offer = hl.create_offer(ids["ada_analyst"], 60000, "2026-05-01")
    hl.send_offer(offer.id)
    hl.accept_offer(offer.id)
    hl.undo()
    entries = last_op(hl)
    assert summary(entries) == [
        ("job", "j1", "updated"),
        ("application", "a1", "updated"),
        ("offer", "o1", "updated"),
    ]
    assert entries[1].diff["stage"] == ["hired", "offer"]


def test_undo_is_made_by_whoever_is_acting(hl) -> None:
    ids = seed(hl)
    hl.move(ids["alan_engineer"], "screen")
    with hl.acting_as("kim"):
        hl.undo()
    (entry,) = last_op(hl)
    assert entry.actor == "kim"
    assert entry.diff["stage"] == ["screen", "applied"]


def test_undo_keeps_earlier_entries(hl) -> None:
    ids = seed(hl)
    hl.update_candidate(ids["grace"], name="Grace B. Hopper")
    before = dump(hl)
    hl.undo()
    hl.undo()
    after = dump(hl)
    assert after[: len(before)] == before
    assert [e["action"] for e in after[len(before) :]] == ["undo", "undo"]
    assert after[-1]["op"] == after[-2]["op"] + 1


def test_nothing_to_undo_writes_nothing(hl) -> None:
    with pytest.raises(NothingToUndo):
        hl.undo()
    assert hl.audit() == []


def test_undo_of_an_import_is_one_operation(hl, tmp_path) -> None:
    seed(hl)
    source = tmp_path / "people.csv"
    source.write_text("name,email\nEdsger,e@example.com\nBarbara,b@example.com\n", encoding="utf-8")
    from hirelane.io.csv_import import import_candidates

    import_candidates(hl, source)
    hl.actor = "sam"
    hl.undo()
    entries = last_op(hl)
    assert summary(entries) == [("candidate", "c4", "deleted"), ("candidate", "c5", "deleted")]
    assert {e.actor for e in entries} == {"sam"}
