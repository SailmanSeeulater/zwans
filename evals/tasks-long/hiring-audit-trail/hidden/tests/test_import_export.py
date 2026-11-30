import csv
import io
import json

import pytest
from conftest import seed
from hirelane.errors import ImportProblem
from hirelane.io.csv_export import candidates_csv
from hirelane.io.csv_import import import_candidates
from hirelane.io.json_export import candidate_document
from hirelane.io.packet import candidate_packet

CSV = """\
name,email,phone,salary_expectation,source,tags,job
Edsger Dijkstra,edsger@example.com,+31 20 555 0101,"65,000",website,algorithms;dutch,j2
Grace Hopper,grace@example.com,,,,navy,
Barbara Liskov,barbara@example.com,,,,,j2
"""


def test_import_creates_updates_and_applies(hl, tmp_path) -> None:
    ids = seed(hl)
    source = tmp_path / "candidates.csv"
    source.write_text(CSV, encoding="utf-8")
    result = import_candidates(hl, source)
    assert (result.created, result.updated, result.unchanged, result.applied) == (2, 1, 0, 2)
    edsger = hl.find_by_email("edsger@example.com")[0]
    assert edsger.salary_expectation == 65000
    assert edsger.tags == ["algorithms", "dutch"]
    assert edsger.source == "website"
    assert hl.find_by_email("barbara@example.com")[0].source == "import"
    assert hl.candidate(ids["grace"]).tags == ["cobol", "navy"]
    assert [a.job_id for a in hl.applications(candidate_id=edsger.id)] == [ids["engineer"]]
    assert [c.id for c in hl.search("dijkstra")] == [edsger.id]


def test_import_matches_rows_by_id(hl, tmp_path) -> None:
    ids = seed(hl)
    source = tmp_path / "ids.csv"
    source.write_text(f"id,phone\n{ids['alan']},555 0199\n{ids['grace']},\n", encoding="utf-8")
    result = import_candidates(hl, source)
    assert (result.updated, result.unchanged) == (1, 1)
    assert hl.candidate(ids["alan"]).phone == "555 0199"


def test_a_bad_row_stops_the_whole_import(hl, tmp_path) -> None:
    seed(hl)
    source = tmp_path / "bad.csv"
    source.write_text(
        "name,email,salary_expectation\nNew Person,new@example.com,\nBad,bad@example.com,lots\n",
        encoding="utf-8",
    )
    with pytest.raises(ImportProblem) as caught:
        import_candidates(hl, source)
    assert caught.value.line == 3
    assert hl.find_by_email("new@example.com") == []
    assert hl.search("person") == []


def test_unknown_columns_are_refused(hl, tmp_path) -> None:
    source = tmp_path / "odd.csv"
    source.write_text("name,shoe_size\nAda,5\n", encoding="utf-8")
    with pytest.raises(ImportProblem):
        import_candidates(hl, source)


def test_csv_export_round_trips(hl) -> None:
    ids = seed(hl)
    hl.forget_candidate(ids["alan"])
    rows = list(csv.DictReader(io.StringIO(candidates_csv(hl))))
    assert [row["id"] for row in rows] == [ids["ada"], ids["grace"]]
    assert rows[0]["salary_expectation"] == "55000"
    assert rows[0]["tags"] == "python"
    assert rows[0]["job"] == ids["analyst"]


def test_json_export_holds_everything_about_one_candidate(hl) -> None:
    ids = seed(hl)
    hl.submit_scorecard(ids["interview"], "kim", 3, "yes")
    hl.create_offer(ids["ada_analyst"], 60000, "2026-05-01")
    document = candidate_document(hl, ids["ada"])
    assert document["candidate"]["name"] == "Ada Lovelace"
    assert [a["id"] for a in document["applications"]] == [ids["ada_analyst"]]
    assert [i["id"] for i in document["interviews"]] == [ids["interview"]]
    assert len(document["scorecards"]) == 1
    assert document["offers"][0]["salary"] == 60000
    assert [n["text"] for n in document["notes"]] == ["Met at the PyData meetup"]
    json.dumps(document)


def test_the_packet(hl) -> None:
    ids = seed(hl)
    hl.submit_scorecard(ids["interview"], "kim", 3, "yes", "Clear thinker")
    hl.create_offer(ids["ada_analyst"], 60000, "2026-05-01")
    packet = candidate_packet(hl, ids["ada"])
    lines = packet.splitlines()
    assert lines[0] == "Ada Lovelace [c1]"
    assert "Email: ada@example.com" in lines
    assert "Applications" in lines and "Interviews" in lines and "Notes" in lines
    assert any("3/4" in line and "Clear thinker" in line for line in lines)
    assert "60000" not in packet
    assert "55000" not in packet
