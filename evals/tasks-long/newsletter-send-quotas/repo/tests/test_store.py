import json

import pytest
from conftest import seed
from mailroom import Mailroom
from mailroom.errors import NothingToUndo, StoreError
from mailroom.store import backup


def test_saving_and_reopening(path, clock) -> None:
    room = Mailroom.open(path, clock=clock)
    ids = seed(room)
    room.send(ids["draft"])
    room.save()
    document = json.loads(path.read_text())
    assert document["format"] == "mailroom"
    assert document["version"] == 2
    again = Mailroom.open(path, clock=clock)
    assert again.campaign(ids["draft"]).status == "sent"
    assert [s.id for s in again.find_subscribers(ids["account"], "ada@example.com")] == [
        ids["ada"],
        ids["ada_club"],
    ]
    assert again.undo() == "send campaign"


def test_a_version_1_file_opens(old_file, clock) -> None:
    room = Mailroom.open(old_file("mailroom-v1.json"), clock=clock)
    acme = room.account("a1")
    assert (acme.name, acme.plan) == ("Acme Coffee", "free")
    assert [s.status for s in room.subscribers_of("l1")] == ["active", "pending", "unsubscribed"]
    assert room.subscriber("s4").fields == {"city": "London"}
    assert room.campaign("c1").recipients == ["s1"]
    kinds = [m.kind for m in room.outbox("a1")]
    assert kinds == ["campaign", "confirmation", "test", "campaign"]
    assert room.accounts.key_for_token("mr_legacy0000000000000000000000001").account_id == "a1"
    room.save()
    assert json.loads(room.store.path.read_text())["version"] == 2


def test_a_version_2_file_opens(old_file, clock) -> None:
    room = Mailroom.open(old_file("mailroom-v2.json"), clock=clock)
    assert [a.name for a in room.accounts.all()] == ["Acme Coffee", "Bistro Blue"]
    assert room.campaign("c3").status == "scheduled"
    assert len(room.outbox("a1")) == 15
    assert room.history()[0]["label"] == "send campaign"


def test_files_from_the_future_are_refused(path) -> None:
    path.write_text(json.dumps({"format": "mailroom", "version": 99, "tables": {}}))
    with pytest.raises(StoreError):
        Mailroom.open(path)
    path.write_text("not json")
    with pytest.raises(StoreError):
        Mailroom.open(path)


def test_undo_walks_back_and_stops(room) -> None:
    ids = seed(room)
    room.unsubscribe(ids["bob"])
    room.tag(ids["cy"], "x")
    assert [entry["label"] for entry in room.history()[:2]] == ["tag", "unsubscribe"]
    assert room.undo() == "tag"
    assert room.undo() == "unsubscribe"
    assert room.subscriber(ids["bob"]).status == "active"
    while room.history():
        room.undo()
    with pytest.raises(NothingToUndo):
        room.undo()


def test_a_failed_change_leaves_nothing_behind(room) -> None:
    ids = seed(room)
    before = len(room.outbox())
    with pytest.raises(Exception):
        room.subscribe_many(ids["club"], [{"email": "dee@example.com"}, {"email": "bad"}])
    assert len(room.outbox()) == before
    assert len(room.subscribers_of(ids["club"])) == 1


def test_backup_and_restore(path, clock, tmp_path) -> None:
    room = Mailroom.open(path, clock=clock)
    ids = seed(room)
    room.save()
    saved = backup.create_backup(room.store, tmp_path / "backups", clock)
    room.delete_subscriber(ids["ada"])
    room.save()
    counts = backup.restore(saved, room.store)
    room.rebuild_indexes()
    assert counts["subscribers"] == 4
    assert room.subscriber(ids["ada"]).email == "ada@example.com"
    assert room.history() == []
    assert backup.describe(saved).startswith(saved.name)


def test_a_damaged_backup_is_refused(path, clock, tmp_path) -> None:
    room = Mailroom.open(path, clock=clock)
    seed(room)
    saved = backup.create_backup(room.store, tmp_path, clock)
    wrapper = json.loads(saved.read_text())
    del wrapper["document"]["tables"]["subscribers"]["s1"]["email"]
    saved.write_text(json.dumps(wrapper))
    with pytest.raises(StoreError):
        backup.restore(saved, room.store)
    assert len(room.subscribers_of("l1")) == 3
