"""Sensitive fields show as "[redacted]" and their values never reach the trail."""

import json

import pytest
from conftest import clock, last_op, seed
from hirelane import Hirelane
from hirelane.io.audit_export import audit_csv
from hirelane.io.csv_import import import_candidates
from hirelane.io.json_export import candidate_document
from hirelane.io.packet import candidate_packet
from hirelane.store import backup

R = ["[redacted]", "[redacted]"]
SECRETS = ["7946", "1990-12-10", "St James", "55000", "60000", "0123 4567", "1 Main St", "71000"]


def trail_text(hl) -> str:
    return json.dumps([entry.to_dict() for entry in hl.audit()])


def leaks(text: str) -> list[str]:
    return [secret for secret in SECRETS if secret in text]


def busy(hl) -> dict[str, str]:
    """The seeded world plus every way a sensitive value can change."""
    ids = seed(hl)
    hl.update_candidate(ids["ada"], phone="0123 4567", address="1 Main St")
    hl.update_candidate(ids["ada"], salary_expectation=71000, birth_date=None)
    offer = hl.create_offer(ids["ada_analyst"], 60000, "2026-05-01")
    hl.send_offer(offer.id)
    hl.update_candidate(ids["ada"], phone="")
    hl.undo()
    return ids


def test_a_new_candidates_sensitive_fields_are_redacted(hl) -> None:
    ids = seed(hl)
    (entry,) = [e for e in hl.audit() if e.record_id == ids["ada"]]
    for field in ("phone", "birth_date", "address", "salary_expectation"):
        assert entry.diff[field] == R, field
    assert entry.diff["name"] == [None, "Ada Lovelace"]


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"phone": "0123 4567"}, "phone"),
        ({"birth_date": "1991-01-01"}, "birth_date"),
        ({"address": "1 Main St"}, "address"),
        ({"salary_expectation": 71000}, "salary_expectation"),
        ({"salary_expectation": None}, "salary_expectation"),
        ({"phone": ""}, "phone"),
    ],
)
def test_changing_a_sensitive_field_shows_only_that_it_changed(hl, changes, field) -> None:
    ids = seed(hl)
    hl.update_candidate(ids["ada"], **changes)
    (entry,) = last_op(hl)
    assert entry.diff == {field: R}


def test_an_unchanged_sensitive_field_is_not_listed(hl) -> None:
    ids = seed(hl)
    hl.update_candidate(ids["ada"], name="Ada King", phone="+44 20 7946 0000")
    (entry,) = last_op(hl)
    assert entry.diff == {"name": ["Ada Lovelace", "Ada King"]}


def test_an_offers_salary_is_redacted(hl) -> None:
    ids = seed(hl)
    hl.create_offer(ids["ada_analyst"], 60000, "2026-05-01")
    (entry,) = last_op(hl)
    assert entry.diff["salary"] == R
    assert entry.diff["start_date"] == [None, "2026-05-01"]


def test_undo_entries_are_redacted_too(hl) -> None:
    ids = seed(hl)
    hl.update_candidate(ids["ada"], salary_expectation=71000)
    hl.undo()
    (entry,) = last_op(hl)
    assert entry.action == "undo"
    assert entry.diff == {"salary_expectation": R}


def test_a_forget_entry_is_redacted(hl) -> None:
    ids = seed(hl)
    hl.forget_candidate(ids["ada"])
    candidate_entry = last_op(hl)[0]
    for field in ("phone", "birth_date", "address", "salary_expectation"):
        assert candidate_entry.diff[field] == R


def test_no_sensitive_value_anywhere_in_the_trail(hl) -> None:
    busy(hl)
    assert leaks(trail_text(hl)) == []


def test_imported_values_are_redacted(hl, tmp_path) -> None:
    seed(hl)
    source = tmp_path / "people.csv"
    source.write_text(
        "name,email,phone,birth_date,address,salary_expectation\n"
        "Edsger,edsger@example.com,0123 4567,1990-12-10,1 Main St,71000\n"
        "Grace Hopper,grace@example.com,0123 4567,,,\n",
        encoding="utf-8",
    )
    import_candidates(hl, source)
    updated, created = last_op(hl)  # c2 before c4
    assert (updated.change, created.change) == ("updated", "created")
    assert created.diff["phone"] == R and created.diff["salary_expectation"] == R
    assert updated.diff == {"phone": R}
    assert leaks(trail_text(hl)) == []


def test_the_data_file_and_backups_hold_no_sensitive_values(tmp_path) -> None:
    path = tmp_path / "hirelane.json"
    hl = Hirelane.open(path, clock=clock())
    busy(hl)
    hl.save()
    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["audit"]
    assert leaks(json.dumps(document["audit"])) == []
    saved = backup.create_backup(hl.store, tmp_path / "backups", hl.clock)
    wrapper = json.loads(saved.read_text(encoding="utf-8"))
    assert leaks(json.dumps(wrapper["document"]["audit"])) == []


def test_exports_hold_no_sensitive_values_in_the_trail(hl) -> None:
    ids = busy(hl)
    assert leaks(audit_csv(hl)) == []
    assert leaks(json.dumps(candidate_document(hl, ids["ada"])["audit"])) == []
    packet = candidate_packet(hl, ids["ada"])
    history = packet.split("\nHistory\n", 1)[1]
    assert leaks(history) == []


def test_the_cli_shows_no_sensitive_values(cli) -> None:
    cli("candidate", "add", "Ada", "--phone", "+44 20 7946 0000", "--salary", "55000")
    cli("candidate", "update", "c1", "--address", "1 Main St", "--birth-date", "1990-12-10")
    cli("job", "add", "Analyst")
    cli("apply", "c1", "j1")
    cli("offer", "create", "a1", "--salary", "60000", "--start", "2026-05-01")
    text = cli("audit")[1]
    assert len(text.splitlines()) == 5
    assert leaks(text) == []
    data = json.loads(cli("--json", "audit")[1])
    assert data[0]["diff"]["phone"] == R
    assert leaks(json.dumps(data)) == []
    assert leaks(cli("export", "audit")[1]) == []
