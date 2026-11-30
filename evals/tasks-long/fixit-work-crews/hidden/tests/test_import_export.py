import csv
import io

import pytest
from conftest import seed
from fixit.errors import ImportProblem
from fixit.io import csv_export, ical, json_export
from fixit.io.csv_import import import_orders


def test_import_creates_and_updates(fx) -> None:
    ids = seed(fx)
    text = (
        "Order,Unit,Summary,Trade,Urgency,Technician\n"
        f"{ids['door']},,,,high,Raj Patel\n"
        f",{ids['upstairs']},Radiator cold,hvac,,{ids['ann']}\n"
        f",{ids['ground']},Squeaky floor,carpentry,low,\n"
    )
    result = import_orders(fx, text)
    assert result.updated == [ids["door"]]
    assert result.created == ["wo4", "wo5"]
    door = fx.order(ids["door"])
    assert (door.priority, door.assignee, door.title) == ("high", ids["raj"], "Broken door")
    radiator = fx.order("wo4")
    assert (radiator.category, radiator.assignee, radiator.status) == ("hvac", ids["ann"], "assigned")
    assert fx.order("wo5").assignee is None


def test_a_bad_row_stops_the_import(fx) -> None:
    ids = seed(fx)
    text = (
        "unit,title,category,assignee\n"
        f"{ids['flat']},Fine one,general,\n"
        f"{ids['flat']},Bad one,electrical,{ids['tom']}\n"
    )
    with pytest.raises(ImportProblem) as caught:
        import_orders(fx, text)
    assert caught.value.line == 3
    assert len(fx.list_orders()) == 3


def test_import_is_one_undo_step(fx) -> None:
    ids = seed(fx)
    import_orders(fx, f"unit,title\n{ids['flat']},One\n{ids['flat']},Two\n")
    assert fx.history()[0]["label"] == "import orders"
    fx.undo()
    assert len(fx.list_orders()) == 3


def test_two_columns_for_one_field(fx) -> None:
    seed(fx)
    with pytest.raises(ImportProblem):
        import_orders(fx, "title,summary\nA,B\n")


def test_csv_export(fx) -> None:
    ids = seed(fx)
    rows = list(csv.reader(io.StringIO(csv_export.csv_text(fx))))
    assert rows[0] == [
        "id",
        "building",
        "unit",
        "title",
        "category",
        "priority",
        "status",
        "assignee",
        "assignees",
        "created_at",
        "due_at",
        "closed_at",
    ]
    assert [row[0] for row in rows[1:]] == [ids["tap"], ids["lights"], ids["door"]]
    assert rows[1][7:9] == [ids["tom"], ids["tom"]]
    assert rows[3][7:9] == ["", ""]


def test_csv_round_trip(fx) -> None:
    ids = seed(fx)
    text = csv_export.csv_text(fx)
    result = import_orders(fx, text)
    assert result.updated == [ids["tap"], ids["lights"], ids["door"]]
    assert fx.order(ids["tap"]).assignee == ids["tom"]


def test_json_export(fx) -> None:
    ids = seed(fx)
    fx.schedule_visit(ids["tap"], "2026-03-02T09:00")
    fx.use_part(ids["tap"], "washer", 2)
    document = json_export.export_document(fx)
    assert document["format"] == "fixit-export"
    assert [b["id"] for b in document["buildings"]] == [ids["elm"], ids["oak"]]
    assert len(document["technicians"]) == 4
    tap = document["orders"][0]
    assert tap["assignee"] == ids["tom"]
    assert tap["visits"][0]["technician_id"] == ids["tom"]
    assert tap["parts"] == [{"part": "washer", "quantity": 2, "technician_id": ids["tom"]}]
    assert document["orders"][2]["assignee"] is None


def test_ical_feed(fx) -> None:
    ids = seed(fx)
    fx.schedule_visit(ids["tap"], "2026-03-03T13:00", 30)
    fx.schedule_visit(ids["tap"], "2026-03-03T09:00", 90)
    fx.schedule_visit(ids["lights"], "2026-03-03T09:00", 30)
    text = ical.feed(fx, ids["tom"])
    assert text.startswith("BEGIN:VCALENDAR\r\n")
    assert text.endswith("END:VCALENDAR\r\n")
    lines = text.split("\r\n")
    assert [line for line in lines if line.startswith("UID:")] == ["UID:v2@fixit", "UID:v1@fixit"]
    assert "DTSTART:20260303T090000Z" in lines
    assert "DTEND:20260303T103000Z" in lines
    assert "SUMMARY:wo1 Leaking tap" in lines
    assert "LOCATION:Elm Court\\, 2A" in lines


def test_ical_leaves_out_cancelled_and_done_visits(fx) -> None:
    ids = seed(fx)
    first = fx.schedule_visit(ids["tap"], "2026-03-03T09:00", 30)
    second = fx.schedule_visit(ids["tap"], "2026-03-03T10:00", 30)
    fx.cancel_visit(first.id)
    fx.complete_visit(second.id)
    assert "BEGIN:VEVENT" not in ical.feed(fx, ids["tom"])
