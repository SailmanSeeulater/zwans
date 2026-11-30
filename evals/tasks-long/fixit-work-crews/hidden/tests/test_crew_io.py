"""CSV export and import, the JSON export, the iCalendar feed and the consistency check."""

import csv
import io
import json

import pytest
from conftest import clock, crew_world
from fixit import Fixit
from fixit.errors import ImportProblem
from fixit.io import csv_export, ical, json_export
from fixit.io.csv_import import import_orders
from fixit.jobs.integrity import check


def exported(fx) -> list[dict]:
    return list(csv.DictReader(io.StringIO(csv_export.csv_text(fx))))


def test_csv_export_has_the_crew_after_the_lead(fx) -> None:
    ids = crew_world(fx)
    fx.add_to_crew(ids["boiler"], ids["kim"])
    text = csv_export.csv_text(fx)
    header = text.splitlines()[0].split(",")
    assert header[header.index("assignee") + 1] == "assignees"
    rows = {row["id"]: row for row in exported(fx)}
    boiler = rows[ids["boiler"]]
    assert (boiler["assignee"], boiler["assignees"]) == ("t1", "t1;t3;t5")
    assert (rows[ids["door"]]["assignee"], rows[ids["door"]]["assignees"]) == ("", "")
    assert rows[ids["tap"]]["assignees"] == "t1"


def test_import_a_crew_column(fx) -> None:
    ids = crew_world(fx)
    text = (
        "unit,title,category,crew\n"
        f"{ids['flat']},Riser leak,plumbing,Raj Patel; {ids['kim']}\n"
        f"{ids['flat']},Odd jobs,general,\n"
    )
    result = import_orders(fx, text)
    riser, odd = (fx.order(order_id) for order_id in result.created)
    assert (riser.assignees, riser.status) == ([ids["raj"], ids["kim"]], "assigned")
    assert (odd.assignees, odd.status) == ([], "new")


def test_import_updates_set_the_whole_crew(fx) -> None:
    ids = crew_world(fx)
    text = (
        "id,assignees\n"
        f"{ids['boiler']},{ids['kim']};{ids['tom']}\n"
        f"{ids['tap']},\n"
    )
    result = import_orders(fx, text)
    assert result.updated == [ids["boiler"], ids["tap"]]
    assert fx.order(ids["boiler"]).assignees == [ids["kim"], ids["tom"]]
    assert fx.order(ids["tap"]).assignees == [ids["tom"]]  # empty cell: left alone


def test_old_single_columns_still_work(fx) -> None:
    ids = crew_world(fx)
    text = f"id,assigned_to\n{ids['boiler']},Kim Novak\n"
    import_orders(fx, text)
    assert fx.order(ids["boiler"]).assignees == [ids["kim"]]


def test_a_crew_column_wins_over_an_old_column(fx) -> None:
    ids = crew_world(fx)
    text = f"id,assignee,assignees\n{ids['boiler']},{ids['kim']},{ids['raj']};{ids['tom']}\n"
    import_orders(fx, text)
    assert fx.order(ids["boiler"]).assignees == [ids["raj"], ids["tom"]]


def test_export_then_import_keeps_crews(fx) -> None:
    ids = crew_world(fx)
    fx.set_lead(ids["boiler"], ids["raj"])
    result = import_orders(fx, csv_export.csv_text(fx))
    assert len(result.updated) == 4
    assert fx.order(ids["boiler"]).assignees == [ids["raj"], ids["tom"]]


@pytest.mark.parametrize(
    "cell",
    ["t1;t1", "t1;t99", "t1;t2"],  # twice, unknown, Ann doesn't do plumbing
)
def test_crew_problems_stop_the_import(fx, cell) -> None:
    ids = crew_world(fx)
    text = f"unit,title,category,assignees\n{ids['flat']},Fine,general,\n{ids['flat']},Pipes,plumbing,{cell}\n"
    with pytest.raises(ImportProblem) as caught:
        import_orders(fx, text)
    assert caught.value.line == 3
    assert len(fx.list_orders()) == 4


def test_json_export_carries_crews(fx) -> None:
    ids = crew_world(fx)
    fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    document = json_export.export_document(fx)
    boiler = next(order for order in document["orders"] if order["id"] == ids["boiler"])
    assert (boiler["assignee"], boiler["assignees"]) == (ids["tom"], [ids["tom"], ids["raj"]])
    visit = boiler["visits"][0]
    assert (visit["technician_id"], visit["technician_ids"]) == (ids["tom"], [ids["tom"], ids["raj"]])
    door = next(order for order in document["orders"] if order["id"] == ids["door"])
    assert (door["assignee"], door["assignees"]) == (None, [])


def uids(text: str) -> list[str]:
    return [line for line in text.split("\r\n") if line.startswith("UID:")]


def test_the_calendar_has_every_visit_that_books_them(fx) -> None:
    ids = crew_world(fx)
    shared = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    alone = fx.schedule_visit(ids["tap"], "2026-03-03T08:00", 60)
    assert uids(ical.feed(fx, ids["tom"])) == [f"UID:{alone.id}@fixit", f"UID:{shared.id}@fixit"]
    assert uids(ical.feed(fx, ids["raj"])) == [f"UID:{shared.id}@fixit"]
    fx.add_to_crew(ids["boiler"], ids["kim"])
    assert uids(ical.feed(fx, ids["kim"])) == [f"UID:{shared.id}@fixit"]
    fx.remove_from_crew(ids["boiler"], ids["raj"])
    assert uids(ical.feed(fx, ids["raj"])) == []


def test_check_is_clean_with_crews(fx) -> None:
    ids = crew_world(fx)
    fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    assert check(fx) == []


def broken(path, change) -> list[str]:
    fx = Fixit.open(path, clock=clock())
    ids = crew_world(fx)
    fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.save()
    document = json.loads(path.read_text("utf-8"))
    change(document["tables"])
    path.write_text(json.dumps(document), "utf-8")
    return check(Fixit.open(path, clock=clock()))


def test_check_finds_a_missing_crew_member(path) -> None:
    def change(tables):
        tables["orders"]["wo4"]["assignees"] = ["t1", "t9"]
        tables["visits"]["v1"]["technician_ids"] = ["t1", "t9"]

    problems = broken(path, change)
    assert any("wo4" in p and "t9" in p for p in problems)
    assert any("v1" in p and "t9" in p for p in problems)


def test_check_finds_an_inactive_member(path) -> None:
    def change(tables):
        tables["technicians"]["t3"]["active"] = False

    problems = broken(path, change)
    assert any("wo4" in p and "t3" in p for p in problems)


def test_check_finds_a_visit_that_doesnt_book_the_crew(path) -> None:
    def change(tables):
        tables["visits"]["v1"]["technician_ids"] = ["t1"]

    problems = broken(path, change)
    assert len(problems) == 1
    assert "v1" in problems[0] and "t3" in problems[0]
