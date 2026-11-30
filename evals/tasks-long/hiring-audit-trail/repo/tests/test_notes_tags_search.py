import pytest
from conftest import seed
from hirelane.errors import InvalidValue, NotFound


def test_notes(hl) -> None:
    ids = seed(hl)
    note = hl.add_note(ids["grace"], "Prefers remote work")
    assert note.id == "n2"
    edited = hl.edit_note(note.id, "Prefers hybrid work")
    assert edited.text == "Prefers hybrid work" and edited.edited_at
    assert [n.text for n in hl.notes(ids["grace"])] == ["Prefers hybrid work"]
    hl.delete_note(note.id)
    assert hl.notes(ids["grace"]) == []
    with pytest.raises(InvalidValue):
        hl.add_note(ids["grace"], "  ")
    with pytest.raises(NotFound):
        hl.delete_note(note.id)


def test_tags(hl) -> None:
    ids = seed(hl)
    hl.tag(ids["grace"], "Python", "remote")
    assert hl.candidate(ids["grace"]).tags == ["cobol", "python", "remote"]
    hl.untag(ids["grace"], "cobol")
    assert [c.id for c in hl.tagged("python")] == [ids["ada"], ids["grace"]]
    assert hl.tag_counts() == {"python": 2, "remote": 1}
    with pytest.raises(InvalidValue):
        hl.tag(ids["grace"], "two words")


def test_bulk_tagging(hl) -> None:
    ids = seed(hl)
    hl.bulk_tag([ids["ada"], ids["grace"], ids["alan"]], "spring-2026")
    assert hl.tag_counts()["spring-2026"] == 3
    hl.undo()
    assert "spring-2026" not in hl.tag_counts()


def test_search_finds_names_addresses_tags_notes_and_jobs(hl) -> None:
    ids = seed(hl)
    assert [c.id for c in hl.search("lovelace")] == [ids["ada"]]
    assert [c.id for c in hl.search("grace@example.com")] == [ids["grace"]]
    assert [c.id for c in hl.search("cobol")] == [ids["grace"]]
    assert [c.id for c in hl.search("pydata")] == [ids["ada"]]
    assert [c.id for c in hl.search("backend")] == [ids["grace"], ids["alan"]]
    assert [c.id for c in hl.search("ada lov")] == [ids["ada"]]
    assert hl.search("nobody") == []


def test_search_follows_changes(hl) -> None:
    ids = seed(hl)
    hl.update_candidate(ids["alan"], name="Alan M. Turing")
    assert [c.id for c in hl.search("turing")] == [ids["alan"]]
    note = hl.add_note(ids["alan"], "Enigma expert")
    assert [c.id for c in hl.search("enigma")] == [ids["alan"]]
    hl.delete_note(note.id)
    assert hl.search("enigma") == []
    hl.update_job(ids["engineer"], title="Platform Engineer")
    assert [c.id for c in hl.search("platform")] == [ids["grace"], ids["alan"]]
    hl.undo()
    assert hl.search("platform") == []
