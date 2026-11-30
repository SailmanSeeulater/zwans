"""Filters, lookups and search find an order through any member of its crew."""

import json

from conftest import crew_world


def ids_of(orders) -> list[str]:
    return [order.id for order in orders]


def test_assignee_filter_matches_any_member(fx) -> None:
    ids = crew_world(fx)
    assert ids_of(fx.find_orders("assignee:t3")) == [ids["boiler"]]
    assert ids_of(fx.find_orders("assignee:t1")) == [ids["tap"], ids["boiler"]]
    assert ids_of(fx.find_orders("assignee:t3 assignee:t2")) == [ids["lights"], ids["boiler"]]


def test_assignee_filter_follows_every_kind_of_crew_change(fx) -> None:
    ids = crew_world(fx)
    fx.add_to_crew(ids["boiler"], ids["kim"])
    assert ids_of(fx.find_orders("assignee:t5")) == [ids["boiler"]]
    fx.set_lead(ids["boiler"], ids["kim"])
    assert ids_of(fx.find_orders("assignee:t1")) == [ids["tap"], ids["boiler"]]
    fx.remove_from_crew(ids["boiler"], ids["tom"])
    assert ids_of(fx.find_orders("assignee:t1")) == [ids["tap"]]
    assert ids_of(fx.find_orders("assignee:t3 status:open")) == [ids["boiler"]]


def test_assignee_none_means_an_empty_crew(fx) -> None:
    ids = crew_world(fx)
    assert ids_of(fx.find_orders("assignee:none")) == [ids["door"]]
    fx.remove_from_crew(ids["tap"], ids["tom"])
    assert ids_of(fx.find_orders("assignee:none")) == [ids["tap"], ids["door"]]
    assert ids_of(fx.list_orders(assignee="none")) == [ids["tap"], ids["door"]]


def test_list_orders_matches_any_member(fx) -> None:
    ids = crew_world(fx)
    assert ids_of(fx.list_orders(assignee=ids["raj"])) == [ids["boiler"]]
    assert ids_of(fx.list_orders(assignee=ids["tom"], status="open")) == [
        ids["tap"],
        ids["boiler"],
    ]


def test_technician_orders_include_crews(fx) -> None:
    ids = crew_world(fx)
    assert ids_of(fx.technician_orders(ids["raj"])) == [ids["boiler"]]
    fx.set_lead(ids["boiler"], ids["raj"])
    assert ids_of(fx.technician_orders(ids["tom"])) == [ids["tap"], ids["boiler"]]


def test_lookups_survive_reopening(path) -> None:
    from conftest import clock
    from fixit import Fixit

    fx = Fixit.open(path, clock=clock())
    ids = crew_world(fx)
    fx.save()
    again = Fixit.open(path, clock=clock())
    assert ids_of(again.find_orders("assignee:t3")) == [ids["boiler"]]
    assert ids_of(again.technician_orders(ids["raj"])) == [ids["boiler"]]
    assert ids_of(again.search("patel")) == [ids["boiler"]]


def test_search_finds_every_member(fx) -> None:
    ids = crew_world(fx)
    assert ids_of(fx.search("patel")) == [ids["boiler"]]
    assert ids_of(fx.search("baker")) == [ids["tap"], ids["boiler"]]
    fx.add_to_crew(ids["boiler"], ids["kim"])
    assert ids_of(fx.search("novak")) == [ids["boiler"]]
    fx.remove_from_crew(ids["boiler"], ids["raj"])
    assert ids_of(fx.search("patel")) == []


def test_renaming_a_member_updates_their_orders(fx) -> None:
    ids = crew_world(fx)
    fx.update_technician(ids["raj"], name="Rajesh Shah")
    assert ids_of(fx.search("shah")) == [ids["boiler"]]
    assert ids_of(fx.search("patel")) == []


def test_undo_puts_lookups_back(fx) -> None:
    ids = crew_world(fx)
    fx.add_to_crew(ids["boiler"], ids["kim"])
    fx.undo()
    assert ids_of(fx.find_orders("assignee:t5")) == []
    assert ids_of(fx.search("novak")) == []


def test_cli_lists_by_any_member(cli) -> None:
    for argv in (
        ("building", "add", "Elm Court"),
        ("unit", "add", "b1", "2A"),
        ("tech", "add", "Tom Baker", "--skill", "plumbing"),
        ("tech", "add", "Raj Patel", "--skill", "plumbing"),
        ("order", "add", "u1", "Boiler swap", "--category", "plumbing",
         "--assignee", "t1", "--assignee", "t2"),
    ):
        code, _, err = cli(*argv)
        assert code == 0, err
    code, out, _ = cli("--json", "order", "list", "--assignee", "t2")
    assert [order["id"] for order in json.loads(out)] == ["wo1"]
    code, out, _ = cli("--json", "tech", "orders", "t2")
    assert [order["id"] for order in json.loads(out)] == ["wo1"]
    code, out, _ = cli("--json", "order", "find", "assignee:t2")
    assert [order["id"] for order in json.loads(out)] == ["wo1"]
