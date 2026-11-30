import json

import pytest
from conftest import seed
from mailroom.errors import ImportProblem
from mailroom.io.csv_export import csv_text
from mailroom.io.csv_import import import_csv, import_text
from mailroom.io.json_export import account_document, list_document

PEOPLE = """email,name,tags,field:city
dee@example.com,Dee,new;beans,Oslo
ADA@example.com,Ada L.,beans,
not-an-address,Nobody,,
eve@example.com,,,
dee@example.com,Dee Two,,Bergen
"""


def test_import_adds_updates_and_skips(room) -> None:
    ids = seed(room)
    result = import_text(room, ids["news"], PEOPLE)
    assert len(result.added) == 2
    assert result.updated == [ids["ada"]]
    assert result.skipped == [(4, "'not-an-address' is not an email address")]
    dee = room.subscriber(result.added[0])
    assert (dee.name, dee.fields, dee.tags) == ("Dee Two", {"city": "Bergen"}, ["beans", "new"])
    assert (dee.status, dee.source) == ("active", "import")
    ada = room.subscriber(ids["ada"])
    assert (ada.name, ada.tags, ada.fields) == ("Ada L.", ["beans", "vip"], {"city": "Berlin"})


def test_imported_people_skip_double_opt_in(room) -> None:
    ids = seed(room)
    result = import_text(room, ids["club"], "email\ndee@example.com\n")
    assert room.subscriber(result.added[0]).status == "active"
    assert [m.to for m in room.outbox() if m.kind == "confirmation"] == ["ada@example.com"]


def test_import_keeps_status_and_is_one_undo_step(room) -> None:
    ids = seed(room)
    room.unsubscribe(ids["bob"])
    result = import_text(
        room, ids["news"], "email,name\nbob@example.com,Robert\nfay@example.com,Fay\n"
    )
    assert result.updated == [ids["bob"]]
    assert room.subscriber(ids["bob"]).status == "unsubscribed"
    assert room.undo() == "import"
    assert room.subscriber(ids["bob"]).name == "Bob"
    assert len(room.subscribers_of(ids["news"])) == 3


def test_import_notice_and_bad_files(room, tmp_path) -> None:
    ids = seed(room)
    import_text(room, ids["news"], PEOPLE)
    notices = room.notices_of(ids["account"], "import.finished")
    assert notices[-1].data == {"list": ids["news"], "added": 2, "updated": 1, "skipped": 1}
    with pytest.raises(ImportProblem):
        import_text(room, ids["news"], "name\nAda\n")
    with pytest.raises(ImportProblem):
        import_csv(room, ids["news"], tmp_path / "missing.csv")


def test_csv_export_round_trips(room) -> None:
    ids = seed(room)
    text = csv_text(room.subscribers_of(ids["news"]))
    lines = text.splitlines()
    assert lines[0] == "email,name,tags,status,joined,field:city"
    assert lines[1].startswith("ada@example.com,Ada,vip,active,")
    other = room.add_list(ids["account"], "Copy")
    result = import_text(room, other.id, text)
    assert len(result.added) == 3


def test_json_exports(room) -> None:
    ids = seed(room)
    room.send(ids["draft"])
    document = list_document(room, ids["club"])
    assert document["list"]["double_opt_in"] is True
    assert [s["status"] for s in document["subscribers"]] == ["pending"]
    whole = account_document(room, ids["account"])
    assert [lst["list"]["id"] for lst in whole["lists"]] == [ids["news"], ids["club"]]
    assert whole["campaigns"][0]["recipients"] == 3
    json.dumps(whole)
