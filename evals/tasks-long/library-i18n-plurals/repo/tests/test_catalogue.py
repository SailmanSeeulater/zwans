import pytest
from conftest import seed
from shelfwise.errors import InvalidValue, NotFound, StateError


def test_titles_and_copies(lib) -> None:
    ids = seed(lib)
    title = lib.title(ids["middlemarch"])
    assert title.author == "George Eliot"
    assert title.subjects == ["novels"]
    assert [c.barcode for c in lib.catalogue.copies_of(title.id)] == ["MAIN-0001", "EAST-0001"]
    assert lib.availability(title.id) == (2, 2)


def test_barcodes_are_made_from_the_branch_code(lib) -> None:
    ids = seed(lib)
    copy = lib.add_copy(ids["dune"], "MAIN")
    assert copy.barcode == "MAIN-0003"
    own = lib.add_copy(ids["dune"], "EAST", barcode="x-77")
    assert own.barcode == "X-77"
    with pytest.raises(InvalidValue, match="already in use"):
        lib.add_copy(ids["dune"], "EAST", barcode="X-77")


def test_isbns_are_checked_and_unique(lib) -> None:
    ids = seed(lib)
    with pytest.raises(InvalidValue, match="not a valid ISBN"):
        lib.add_title("Bad", isbn="9780141439548")
    with pytest.raises(InvalidValue, match="already used by t1"):
        lib.add_title("Again", isbn="978-0-14-143954-9")
    lib.add_title("Ten digits", isbn="0-306-40615-2")
    edited = lib.edit_title(ids["dune"], isbn="9780441013593", year="1966")
    assert (edited.isbn, edited.year) == ("9780441013593", 1966)


def test_years_and_empty_titles(lib) -> None:
    with pytest.raises(InvalidValue, match="is not a year"):
        lib.add_title("Future", year=3000)
    with pytest.raises(InvalidValue, match="can't be empty"):
        lib.add_title("  ")


def test_unknown_records(lib) -> None:
    seed(lib)
    with pytest.raises(NotFound, match="No title 't9'"):
        lib.title("t9")
    with pytest.raises(NotFound, match="No copy with the barcode NOPE-1"):
        lib.copy("nope-1")
    with pytest.raises(NotFound, match="No branch 'WEST'"):
        lib.add_copy("t1", "WEST")


def test_lost_and_withdrawn_copies(lib) -> None:
    ids = seed(lib)
    lib.mark_lost(ids["m2"])
    assert lib.availability(ids["middlemarch"]) == (1, 1)
    with pytest.raises(StateError, match="already marked lost"):
        lib.mark_lost(ids["m2"])
    lib.checkout(ids["m1"], ids["ada"])
    with pytest.raises(StateError, match="check it in first"):
        lib.withdraw(ids["m1"])
    lib.withdraw(ids["d1"])
    with pytest.raises(StateError, match="already withdrawn"):
        lib.withdraw(ids["d1"])


def test_branches(lib) -> None:
    seed(lib)
    with pytest.raises(InvalidValue, match="already a branch"):
        lib.add_branch("main", "Another")
    with pytest.raises(InvalidValue, match="not a branch code"):
        lib.add_branch("M", "Too short")
    lib.close_branch("EAST")
    with pytest.raises(StateError, match="East Branch is closed"):
        lib.checkout("EAST-0001", "m1")
    with pytest.raises(StateError, match="already closed"):
        lib.close_branch("EAST")
    lib.open_branch("EAST")
    assert lib.checkout("EAST-0001", "m1").branch_id == "b2"


def test_search(lib) -> None:
    ids = seed(lib)
    assert [t.id for t in lib.search("eliot")] == [ids["middlemarch"]]
    assert [t.id for t in lib.search("middle")] == [ids["middlemarch"]]
    assert [t.id for t in lib.search("science fic")] == [ids["dune"]]
    assert [t.id for t in lib.search("978-0141439549")] == [ids["middlemarch"]]
    assert lib.search("nothing here") == []
    lib.edit_title(ids["atlas"], subjects=["Islands", "maps"])
    assert [t.id for t in lib.search("maps")] == [ids["atlas"]]


def test_search_ignores_accents(lib) -> None:
    lib.add_title("Wuthering Heights", author="Emily Brontë")
    assert len(lib.search("bronte")) == 1
