import pytest
from conftest import seed
from hirelane.errors import Conflict, NothingToUndo


def test_undo_takes_back_one_change_at_a_time(hl) -> None:
    ids = seed(hl)
    hl.update_candidate(ids["grace"], name="Grace B. Hopper")
    hl.tag(ids["grace"], "navy")
    assert hl.undo() == "tag"
    assert hl.candidate(ids["grace"]).tags == ["cobol"]
    assert hl.undo() == "update candidate"
    assert hl.candidate(ids["grace"]).name == "Grace Hopper"
    assert [c.id for c in hl.search("hopper")] == [ids["grace"]]


def test_undo_of_a_change_with_side_effects(hl) -> None:
    ids = seed(hl)
    offer = hl.create_offer(ids["ada_analyst"], 60000, "2026-05-01")
    hl.send_offer(offer.id)
    hl.accept_offer(offer.id)
    hl.undo()
    assert hl.offer(offer.id).status == "sent"
    assert hl.application(ids["ada_analyst"]).stage == "offer"
    assert hl.job(ids["analyst"]).status == "open"
    assert hl.board(ids["analyst"])["offer"] == [ids["ada_analyst"]]


def test_a_failed_change_leaves_nothing_behind(hl) -> None:
    ids = seed(hl)
    hl.add_candidate("Edsger", emails=["edsger@example.com"])
    before = len(hl.history())
    with pytest.raises(Conflict):
        hl.update_candidate(ids["grace"], name="G", emails=["edsger@example.com"])
    assert hl.candidate(ids["grace"]).name == "Grace Hopper"
    assert len(hl.history()) == before


def test_nothing_to_undo(hl) -> None:
    with pytest.raises(NothingToUndo):
        hl.undo()


def test_history_shows_labels_newest_first(hl) -> None:
    seed(hl)
    labels = [entry["label"] for entry in hl.history()]
    assert labels[:3] == ["add note", "schedule interview", "move"]
    assert labels[-1] == "add job"


def test_forgetting_erases_personal_data(hl) -> None:
    ids = seed(hl)
    hl.reject(ids["ada_analyst"])
    forgotten = hl.forget_candidate(ids["ada"])
    assert forgotten.name == "[forgotten]"
    assert forgotten.emails == []
    assert (forgotten.phone, forgotten.birth_date, forgotten.address) == ("", None, "")
    assert forgotten.salary_expectation is None
    assert forgotten.tags == []
    assert forgotten.status == "forgotten"
    assert hl.notes(ids["ada"]) == []
    assert hl.outbox(status="queued") == []
    assert hl.search("lovelace") == []
    assert hl.search("pydata") == []
    assert [c.id for c in hl.list_candidates()] == [ids["grace"], ids["alan"]]
    assert len(hl.list_candidates(include_forgotten=True)) == 3
    assert hl.application(ids["ada_analyst"]).stage == "rejected"


def test_a_forget_cannot_be_undone(hl) -> None:
    ids = seed(hl)
    hl.forget_candidate(ids["ada"])
    assert hl.history() == []
    with pytest.raises(NothingToUndo):
        hl.undo()
