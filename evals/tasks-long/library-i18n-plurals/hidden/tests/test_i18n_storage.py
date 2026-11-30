"""Languages in the data file, old files, undo, backups and exports (README rule 17)."""

import csv
import io
import json

from conftest import seed
from shelfwise import FixedClock, Library
from shelfwise.io.csv_export import members_csv
from shelfwise.io.json_export import member_document
from shelfwise.storage.backup import create_backup, restore_backup


def test_languages_are_saved(path, clock) -> None:
    lib = Library.open(path, clock=clock)
    seed(lib)
    lib.set_default_language("de")
    lib.update_member("m1", language="pl")
    lib.save()
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["version"] == 3
    assert document["tables"]["settings"]["library"]["language"] == "de"
    assert document["tables"]["members"]["m1"]["language"] == "pl"
    assert document["tables"]["members"]["m2"]["language"] is None
    assert document["tables"]["notices"]["n1"]["language"] == "en"
    again = Library.open(path, clock=clock)
    assert again.default_language == "de"
    assert again.member("m1").language == "pl"
    assert again.member("m2").language is None


def test_a_v2_file(old_file, clock) -> None:
    lib = Library.open(old_file("library-v2.json"), clock=clock)
    assert lib.default_language == "en"
    assert lib.member("m1").language is None
    assert lib.member("m2").language is None
    assert [n.language for n in lib.notices_of("m1")] == ["en", "en"]
    lib.save()
    document = json.loads(lib.path.read_text(encoding="utf-8"))
    assert document["version"] == 3
    assert document["tables"]["settings"]["library"]["language"] == "en"
    assert document["tables"]["members"]["m1"]["language"] is None
    assert {n["language"] for n in document["tables"]["notices"].values()} == {"en"}


def test_a_v1_file(old_file, clock) -> None:
    lib = Library.open(old_file("library-v1.json"), clock=clock)
    assert lib.default_language == "en"
    assert lib.member("m1").language is None
    lib.save()
    document = json.loads(lib.path.read_text(encoding="utf-8"))
    assert document["tables"]["settings"]["library"]["language"] == "en"


def test_language_changes_are_undone(lib) -> None:
    ids = seed(lib)
    lib.set_default_language("pl")
    assert lib.undo() == "set_language"
    assert lib.default_language == "en"
    lib.update_member(ids["ada"], language="fr")
    lib.update_member(ids["ada"], language="")
    lib.undo()
    assert lib.member(ids["ada"]).language == "fr"
    lib.undo()
    assert lib.member(ids["ada"]).language is None


def test_restoring_a_v2_backup(path, old_file) -> None:
    info = restore_backup(path, old_file("library-v2.json"))
    assert info.members == 2
    lib = Library.open(path, clock=FixedClock("2026-03-02"))
    assert lib.default_language == "en"
    assert lib.member("m2").language is None
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 3


def test_backups_keep_languages(path, clock, tmp_path) -> None:
    lib = Library.open(path, clock=clock)
    seed(lib)
    lib.set_default_language("fr")
    lib.update_member("m2", language="de")
    lib.save()
    backup = create_backup(path, clock.today())
    lib.set_default_language("en")
    lib.save()
    restore_backup(path, backup)
    again = Library.open(path, clock=clock)
    assert again.default_language == "fr"
    assert again.member("m2").language == "de"


def test_member_exports(lib) -> None:
    ids = seed(lib)
    lib.update_member(ids["grace"], language="pl")
    rows = list(csv.DictReader(io.StringIO(members_csv(lib))))
    assert list(rows[0])[-1] == "language"
    assert [row["language"] for row in rows] == ["", "pl", ""]
    document = member_document(lib, ids["grace"])
    assert document["member"]["language"] == "pl"
    assert document["notices"][0]["language"] == "en"


def test_an_export_imports_back_with_its_languages(lib) -> None:
    from shelfwise.io.csv_import import import_members

    ids = seed(lib)
    lib.update_member(ids["grace"], language="pl")
    text = members_csv(lib)
    lib.update_member(ids["grace"], language="de")
    result = import_members(lib, text)
    assert (result.added, result.updated, result.skipped) == (0, 3, [])
    assert lib.member(ids["grace"]).language == "pl"
