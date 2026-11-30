"""Forgetting a candidate scrubs their name, addresses and notes out of the trail."""

import json

from conftest import dump, last_op, seed

F = "[forgotten]"


def text_of(entries) -> str:
    return json.dumps([entry.to_dict() for entry in entries])


def renamed_and_forgotten(hl) -> dict[str, str]:
    ids = seed(hl)
    hl.update_candidate(ids["ada"], name="Augusta Ada King", emails=["countess@example.com"])
    hl.update_candidate(ids["ada"], emails=["countess@example.com", "aak@example.com"])
    hl.add_note(ids["ada"], "Asked about the Analytical Engine")
    hl.edit_note("n1", "Met at the PyData London meetup")
    hl.forget_candidate(ids["ada"])
    return ids


def test_every_name_and_address_the_candidate_had_is_scrubbed(hl) -> None:
    renamed_and_forgotten(hl)
    text = text_of(hl.audit())
    for gone in (
        "Ada Lovelace",
        "Augusta Ada King",
        "ada@example.com",
        "countess@example.com",
        "aak@example.com",
    ):
        assert gone not in text, gone


def test_note_texts_are_scrubbed_but_nulls_stay(hl) -> None:
    ids = renamed_and_forgotten(hl)
    notes = [e for e in hl.audit() if e.record_type == "note" and e.candidate == ids["ada"]]
    assert notes
    for entry in notes:
        old, new = entry.diff["text"]
        assert old in (None, F) and new in (None, F)
    created = [e for e in notes if e.change == "created"]
    assert created[0].diff["text"] == [None, F]
    assert "PyData" not in text_of(hl.audit())
    assert "Analytical Engine" not in text_of(hl.audit())


def test_entries_are_kept_with_their_numbers_and_actors(hl) -> None:
    ids = seed(hl)
    with hl.acting_as("kim"):
        hl.update_candidate(ids["ada"], name="Ada King")
    before = hl.audit()
    hl.forget_candidate(ids["ada"])
    after = hl.audit()
    assert len(after) == len(before) + 2  # the candidate, and their one note
    for old, new in zip(before, after, strict=False):
        assert (old.seq, old.op, old.at, old.actor, old.action) == (
            new.seq,
            new.op,
            new.at,
            new.actor,
            new.action,
        )
        assert (old.record_type, old.record_id, old.candidate, old.change) == (
            new.record_type,
            new.record_id,
            new.candidate,
            new.change,
        )
    rename = [e for e in after if e.action == "candidate.update"][0]
    assert rename.actor == "kim"
    assert rename.diff == {"name": [F, F]}


def test_the_forget_entries_are_scrubbed_too(hl) -> None:
    ids = seed(hl)
    hl.forget_candidate(ids["ada"])
    candidate, note = last_op(hl)
    assert candidate.action == note.action == "candidate.forget"
    assert candidate.diff["name"] == [F, F]
    assert candidate.diff["emails"] == [[F], []]
    assert candidate.diff["tags"] == [["python"], []]
    assert candidate.diff["status"] == ["active", "forgotten"]
    assert note.change == "deleted"
    assert note.diff["text"] == [F, None]


def test_the_scrub_reaches_other_records_entries(hl) -> None:
    ids = seed(hl)
    hl.update_candidate(ids["grace"], emails=["grace@example.com", "shared@example.com"])
    hl.update_candidate(ids["grace"], emails=["grace@example.com"])
    hl.update_candidate(ids["ada"], emails=["ada@example.com", "shared@example.com"])
    hl.forget_candidate(ids["ada"])
    grace_entries = [e for e in hl.audit() if e.record_id == ids["grace"]]
    assert grace_entries[1].diff["emails"] == [
        ["grace@example.com"],
        ["grace@example.com", F],
    ]
    assert grace_entries[2].diff["emails"] == [["grace@example.com", F], ["grace@example.com"]]


def test_other_candidates_are_untouched(hl) -> None:
    ids = seed(hl)
    before = [e for e in dump(hl) if e["candidate"] != ids["ada"]]
    hl.forget_candidate(ids["ada"])
    after = [e for e in dump(hl) if e["candidate"] != ids["ada"]]
    assert after == before
    assert "Grace Hopper" in json.dumps(after)


def test_other_fields_of_the_candidates_entries_stay(hl) -> None:
    ids = seed(hl)
    hl.forget_candidate(ids["ada"])
    created = [e for e in hl.audit() if e.record_id == ids["ada"]][0]
    assert created.diff["source"] == [None, "meetup"]
    assert created.diff["tags"] == [None, ["python"]]
    assert created.diff["name"] == [None, F]
    assert created.diff["emails"] == [None, [F]]
