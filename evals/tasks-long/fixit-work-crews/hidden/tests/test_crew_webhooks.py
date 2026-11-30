"""Payloads keep the single fields and add the lists; every crew change sends order.assigned."""

import pytest
from conftest import crew_world


def events(fx) -> list[str]:
    return [message.event for message in fx.outbox()]


def test_order_payloads_carry_the_crew(fx) -> None:
    fx.subscribe("https://hooks.example/all", ["order.created"])
    ids = crew_world(fx)
    boiler = fx.outbox()[-1].payload["order"]
    assert boiler["id"] == ids["boiler"]
    assert boiler["assignees"] == [ids["tom"], ids["raj"]]
    assert boiler["assignee"] == ids["tom"]
    door = fx.outbox()[2].payload["order"]
    assert (door["assignee"], door["assignees"]) == (None, [])


def test_creating_with_a_crew_sends_no_order_assigned(fx) -> None:
    ids = crew_world(fx)
    fx.subscribe("https://hooks.example/all", "*")
    fx.create_order(ids["flat"], "Pipes", category="plumbing", assignees=[ids["raj"], ids["kim"]])
    assert events(fx) == ["order.created"]


def test_visit_payloads_carry_everyone_booked(fx) -> None:
    ids = crew_world(fx)
    fx.subscribe("https://hooks.example/all", ["visit.scheduled"])
    fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    visit = fx.outbox()[0].payload["visit"]
    assert visit["technician_ids"] == [ids["tom"], ids["raj"]]
    assert visit["technician_id"] == ids["tom"]


@pytest.mark.parametrize(
    "call,previous,previous_crew,crew",
    [
        (lambda fx, ids: fx.add_to_crew(ids["boiler"], ids["kim"]), "tom", ["tom", "raj"],
         ["tom", "raj", "kim"]),
        (lambda fx, ids: fx.remove_from_crew(ids["boiler"], ids["tom"]), "tom", ["tom", "raj"],
         ["raj"]),
        (lambda fx, ids: fx.set_lead(ids["boiler"], ids["raj"]), "tom", ["tom", "raj"],
         ["raj", "tom"]),
        (lambda fx, ids: fx.set_crew(ids["boiler"], [ids["kim"]]), "tom", ["tom", "raj"],
         ["kim"]),
        (lambda fx, ids: fx.unassign(ids["boiler"]), "tom", ["tom", "raj"], []),
        (lambda fx, ids: fx.assign(ids["door"], ids["raj"]), None, [], ["raj"]),
    ],
)
def test_every_crew_change_sends_one_order_assigned(fx, call, previous, previous_crew, crew):
    ids = crew_world(fx)
    fx.subscribe("https://hooks.example/all", "*")
    call(fx, ids)
    assert events(fx) == ["order.assigned"]
    payload = fx.outbox()[0].payload
    assert payload["previous"] == (ids[previous] if previous else None)
    assert payload["previous_assignees"] == [ids[name] for name in previous_crew]
    assert payload["order"]["assignees"] == [ids[name] for name in crew]
    assert payload["order"]["assignee"] == (ids[crew[0]] if crew else None)


def test_an_order_event_is_about_every_member(fx) -> None:
    ids = crew_world(fx)
    fx.subscribe("https://hooks.example/raj", "*", technician_id=ids["raj"])
    fx.update_order(ids["boiler"], title="Boiler replacement")
    fx.start_order(ids["boiler"])
    fx.update_order(ids["tap"], title="Tap")  # Tom only
    assert events(fx) == ["order.updated", "order.status_changed"]


def test_order_assigned_is_also_about_who_left(fx) -> None:
    ids = crew_world(fx)
    fx.subscribe("https://hooks.example/raj", "*", technician_id=ids["raj"])
    fx.subscribe("https://hooks.example/kim", "*", technician_id=ids["kim"])
    fx.set_crew(ids["boiler"], [ids["tom"], ids["kim"]])  # Raj leaves, Kim joins
    assert sorted(m.subscription_id for m in fx.outbox()) == ["wh1", "wh2"]
    fx.update_order(ids["boiler"], title="Boiler replacement")  # Kim only now
    assert [m.subscription_id for m in fx.outbox()][2:] == ["wh2"]


def test_a_visit_event_is_about_everyone_it_books(fx) -> None:
    ids = crew_world(fx)
    fx.subscribe("https://hooks.example/raj", "*", technician_id=ids["raj"])
    visit = fx.schedule_visit(ids["boiler"], "2026-03-03T10:00", 60)
    fx.complete_visit(visit.id)
    assert events(fx) == ["visit.scheduled", "visit.completed"]


def test_cli_json_shows_both_fields(cli) -> None:
    import json

    for argv in (
        ("building", "add", "Elm Court"),
        ("unit", "add", "b1", "2A"),
        ("tech", "add", "Tom Baker", "--skill", "plumbing"),
        ("tech", "add", "Raj Patel", "--skill", "plumbing"),
        ("order", "add", "u1", "Boiler swap", "--category", "plumbing",
         "--assignee", "Raj Patel", "--assignee", "t1"),
        ("visit", "add", "wo1", "2026-03-02T09:00"),
    ):
        code, _, err = cli(*argv)
        assert code == 0, err
    code, out, _ = cli("--json", "order", "show", "wo1")
    order = json.loads(out)
    assert (order["assignee"], order["assignees"]) == ("t2", ["t2", "t1"])
    code, out, _ = cli("--json", "visit", "list")
    visit = json.loads(out)[0]
    assert (visit["technician_id"], visit["technician_ids"]) == ("t2", ["t2", "t1"])
