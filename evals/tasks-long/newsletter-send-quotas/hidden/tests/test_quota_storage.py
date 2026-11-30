"""Message counts in the data file: version 3, old files, backups and undo."""

import json

import pytest
from conftest import DATA, fill, limit, seed
from mailroom import FixedClock, Mailroom
from mailroom.errors import QuotaExceeded
from mailroom.jobs import deliver, prune
from mailroom.store import backup


def used(room, account_id="a1") -> int:
    return room.usage(account_id)["messages"]["used"]


def test_counts_survive_saving_and_reopening(path, clock) -> None:
    room = Mailroom.open(path, clock=clock)
    ids = seed(room)
    room.send(ids["draft"])
    room.save()
    assert json.loads(path.read_text())["version"] == 3
    again = Mailroom.open(path, clock=clock)
    assert used(again) == 3


def test_counts_survive_pruning_after_reopening(path, clock) -> None:
    room = Mailroom.open(path, clock=clock)
    ids = seed(room)
    room.send(ids["draft"])
    deliver(room)
    clock.advance(days=2)
    prune(room, 1)
    room.save()
    assert used(Mailroom.open(path, clock=FixedClock("2026-03-20T00:00:00Z"))) == 3


@pytest.mark.parametrize(
    ("now", "account", "expected"),
    [
        (
            "2026-01-20T00:00:00Z",
            "a1",
            6,
        ),  # a test send and five campaign messages; no confirmations
        ("2026-02-20T00:00:00Z", "a1", 6),
        ("2026-03-20T00:00:00Z", "a1", 1),  # one autoresponder message
        ("2026-03-20T00:00:00Z", "a2", 2),
    ],
)
def test_a_version_2_file_opens_with_counts_rebuilt(old_file, now, account, expected) -> None:
    room = Mailroom.open(old_file("mailroom-v2.json"), clock=FixedClock(now))
    assert used(room, account) == expected


def test_a_version_1_file_opens_with_counts_rebuilt(old_file) -> None:
    path = old_file("mailroom-v1.json")
    assert used(Mailroom.open(path, clock=FixedClock("2026-01-31T00:00:00Z"))) == 1
    assert used(Mailroom.open(path, clock=FixedClock("2026-02-01T00:00:00Z"))) == 2


def test_rebuilt_counts_are_saved_as_version_3(old_file) -> None:
    path = old_file("mailroom-v2.json")
    clock = FixedClock("2026-03-25T00:00:00Z")
    room = Mailroom.open(path, clock=clock)
    room.save()
    document = json.loads(path.read_text())
    assert document["version"] == 3
    # drop the outbox: the counts no longer depend on it
    document["tables"]["outbox"] = {}
    path.write_text(json.dumps(document))
    assert used(Mailroom.open(path, clock=clock), "a2") == 2


def test_rebuilt_counts_are_enforced(old_file) -> None:
    room = Mailroom.open(old_file("mailroom-v2.json"), clock=FixedClock("2026-02-25T00:00:00Z"))
    limit(room, messages=8)
    campaign = room.add_campaign("l1", subject="More", body="")
    with pytest.raises(QuotaExceeded) as refused:
        room.send(campaign.id)
    assert refused.value.used == 6


def test_the_old_undo_history_still_works(old_file) -> None:
    room = Mailroom.open(old_file("mailroom-v2.json"), clock=FixedClock("2026-03-25T00:00:00Z"))
    assert room.undo() == "send campaign"
    assert room.campaign("c4").status == "draft"
    assert used(room, "a2") == 2


def test_a_backup_holds_the_counts(path, clock, tmp_path) -> None:
    room = Mailroom.open(path, clock=clock)
    ids = seed(room)
    room.send(ids["draft"])
    room.save()
    saved = backup.create_backup(room.store, tmp_path / "backups", clock)
    room.send_test(ids["draft"], ["me@acme.example", "you@acme.example"])
    assert used(room) == 5
    backup.restore(saved, room.store)
    room.rebuild_indexes()
    assert used(room) == 3


def test_restoring_brings_back_the_counts_it_had_even_when_higher(path, clock, tmp_path) -> None:
    room = Mailroom.open(path, clock=clock)
    ids = seed(room)
    empty = backup.create_backup(room.store, tmp_path / "early", clock)
    room.send(ids["draft"])
    full = backup.create_backup(room.store, tmp_path / "late", clock)
    backup.restore(empty, room.store)
    assert used(room) == 0
    backup.restore(full, room.store)
    assert used(room) == 3


def test_an_old_backup_restores_with_counts_rebuilt(path, tmp_path) -> None:
    clock = FixedClock("2026-01-20T00:00:00Z")
    document = json.loads((DATA / "mailroom-v2.json").read_text())
    old = tmp_path / "mailroom-20260301T080000Z.json"
    old.write_text(
        json.dumps({"backup": {"created_at": "2026-03-01T08:00:00Z"}, "document": document})
    )
    room = Mailroom.open(path, clock=clock)
    backup.restore(old, room.store)
    room.rebuild_indexes()
    assert used(room) == 6


def test_the_cli_backup_and_restore_keep_counts(cli) -> None:
    cli("account", "add", "Acme Coffee")
    cli("list", "add", "News")
    cli("sub", "add", "l1", "ada@example.com")
    cli("campaign", "add", "l1", "--subject", "Hi", "--body", "x")
    cli("campaign", "test", "c1", "a@x.example", "b@x.example")
    saved = cli("backup")[1].strip().removeprefix("Saved ")
    cli("campaign", "send", "c1")
    assert json.loads(cli("--json", "usage")[1])["messages"]["used"] == 3
    cli("restore", saved)
    assert json.loads(cli("--json", "usage")[1])["messages"]["used"] == 2


def test_counts_are_never_part_of_undo(path, clock) -> None:
    room = Mailroom.open(path, clock=clock)
    ids = seed(room)
    fill(room, ids["news"], 1)
    room.send_test(ids["draft"], ["me@acme.example"])
    room.send(ids["draft"])
    room.save()
    again = Mailroom.open(path, clock=clock)
    assert again.undo() == "send campaign"
    assert again.undo() == "add subscriber"
    assert used(again) == 5
