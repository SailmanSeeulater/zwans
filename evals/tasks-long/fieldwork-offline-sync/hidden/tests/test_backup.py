import json

import pytest
from conftest import clock, seed
from fieldbook import Fieldbook
from fieldbook.errors import StoreError
from fieldbook.store.backup import create_backup, list_backups, restore_backup


def test_a_backup_restores(path) -> None:
    fb = Fieldbook.open(path, clock=clock())
    ids = seed(fb)
    fb.save()
    backup = create_backup(fb.store, fb.clock)
    assert backup.parent == path.parent / "backups"
    fb.remove_site(ids["harbour"])
    fb.save()
    restore_backup(backup, path, "restored")
    again = Fieldbook.open(path)
    assert again.site(ids["harbour"]).open_findings == 2
    assert again.history() == []
    assert list_backups(path) == [backup]


def test_a_damaged_backup_is_refused(path) -> None:
    fb = Fieldbook.open(path, clock=clock())
    seed(fb)
    backup = create_backup(fb.store, fb.clock)
    document = json.loads(backup.read_text("utf-8"))
    document["tables"]["findings"] = {}
    backup.write_text(json.dumps(document), "utf-8")
    with pytest.raises(StoreError):
        restore_backup(backup, path, "restored")


def test_backups_keep_settings(path) -> None:
    fb = Fieldbook.open(path, clock=clock())
    fb.set_setting("report_title", "Round")
    backup = create_backup(fb.store, fb.clock)
    restore_backup(backup, path, "restored")
    assert Fieldbook.open(path).setting("report_title") == "Round"
