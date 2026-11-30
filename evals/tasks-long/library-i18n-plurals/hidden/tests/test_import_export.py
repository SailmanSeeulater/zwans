import csv
import io
import json

import pytest
from conftest import seed
from shelfwise.errors import InvalidValue
from shelfwise.io.csv_export import loans_csv, members_csv, titles_csv
from shelfwise.io.csv_import import import_members, import_titles
from shelfwise.io.json_export import member_document

TITLES = """title,author,isbn,year,subjects,branch,copies
Middlemarch,George Eliot,9780141439549,1872,classics;novels,EAST,2
Kindred,Octavia E. Butler,,1979,science fiction,MAIN,1
,Nobody,,,,,
Bad isbn,Someone,12345,,,,
Lots,Someone,,,,WEST,3
"""

MEMBERS = """name,card,email,branch
Ada King,100001,countess@example.org,EAST
Edsger Dijkstra,100010,ewd@example.org,MAIN
Nobody,12,,
Barbara Liskov,100011,,NORTH
"""


def test_importing_titles(lib) -> None:
    ids = seed(lib)
    result = import_titles(lib, TITLES)
    assert (result.added, result.updated) == (1, 1)
    assert [line for line, _ in result.skipped] == [4, 5, 6]
    assert "has no title" in str(result.skipped[0][1])
    assert "not a valid ISBN" in str(result.skipped[1][1])
    assert "No branch 'WEST'" in str(result.skipped[2][1])
    middlemarch = lib.title(ids["middlemarch"])
    assert (middlemarch.year, middlemarch.subjects) == (1872, ["classics", "novels"])
    assert lib.availability(ids["middlemarch"]) == (4, 4)
    assert [t.title for t in lib.search("butler")] == ["Kindred"]


def test_an_import_is_one_undo_step(lib) -> None:
    seed(lib)
    import_titles(lib, TITLES)
    assert lib.undo() == "import_titles"
    assert lib.search("kindred") == []


def test_a_file_without_the_required_columns(lib) -> None:
    with pytest.raises(InvalidValue, match="no 'card' column"):
        import_members(lib, "name,email\nAda,a@example.org\n")


def test_importing_members(lib) -> None:
    ids = seed(lib)
    result = import_members(lib, MEMBERS)
    assert (result.added, result.updated) == (1, 1)
    assert [line for line, _ in result.skipped] == [4, 5]
    ada = lib.member(ids["ada"])
    assert (ada.name, ada.email, ada.branch_id) == ("Ada King", "countess@example.org", "b2")
    edsger = lib.member("100010")
    assert [n.kind for n in lib.notices_of(edsger.id)] == ["welcome"]


def test_import_from_a_file(lib, tmp_path) -> None:
    seed(lib)
    source = tmp_path / "members.csv"
    source.write_text(MEMBERS, encoding="utf-8")
    assert import_members(lib, source).added == 1
    with pytest.raises(InvalidValue, match="Can't read"):
        import_members(lib, tmp_path / "missing.csv")


def test_csv_exports(lib) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    titles = list(csv.DictReader(io.StringIO(titles_csv(lib))))
    assert titles[0] == {
        "id": "t1",
        "title": "Middlemarch",
        "author": "George Eliot",
        "isbn": "9780141439549",
        "year": "1871",
        "subjects": "novels",
        "copies": "2",
    }
    members = list(csv.DictReader(io.StringIO(members_csv(lib))))
    assert [m["branch"] for m in members] == ["MAIN", "EAST", ""]
    assert list(members[0]) == [
        "id",
        "name",
        "card",
        "email",
        "branch",
        "status",
        "blocked_until",
        "language",
    ]
    loans = list(csv.DictReader(io.StringIO(loans_csv(lib))))
    assert loans[0]["due_on"] == "2026-03-23"
    assert loans[0]["returned_on"] == ""


def test_exports_round_trip_through_the_importer(lib) -> None:
    seed(lib)
    result = import_members(lib, members_csv(lib))
    assert (result.added, result.updated, result.skipped) == (0, 3, [])


def test_member_json_export(lib) -> None:
    ids = seed(lib)
    lib.checkout(ids["m1"], ids["ada"])
    lib.place_hold(ids["atlas"], ids["ada"], "MAIN")
    document = member_document(lib, "100001")
    assert document["member"]["card"] == "100001"
    assert document["loans"][0]["title"] == "Middlemarch"
    assert document["holds"][0]["status"] == "in_transit"
    assert [n["kind"] for n in document["notices"]] == ["welcome"]
    json.dumps(document)
