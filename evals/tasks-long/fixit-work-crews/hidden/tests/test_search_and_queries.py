import pytest
from conftest import seed
from fixit.errors import ValidationError


def ids_of(orders) -> list[str]:
    return [order.id for order in orders]


def test_search_by_title_building_and_people(fx) -> None:
    ids = seed(fx)
    assert ids_of(fx.search("tap")) == [ids["tap"]]
    assert ids_of(fx.search("elm")) == [ids["tap"], ids["lights"]]
    assert ids_of(fx.search("rosa")) == [ids["tap"]]
    assert ids_of(fx.search("baker")) == [ids["tap"]]
    assert ids_of(fx.search("kitchen drip")) == [ids["tap"]]
    assert ids_of(fx.search("nothing")) == []


def test_search_follows_assignments_and_renames(fx) -> None:
    ids = seed(fx)
    fx.assign(ids["door"], ids["raj"])
    assert ids_of(fx.search("patel")) == [ids["door"]]
    fx.update_technician(ids["raj"], name="Rajesh Shah")
    assert ids_of(fx.search("patel")) == []
    assert ids_of(fx.search("shah")) == [ids["door"]]
    fx.update_building(ids["oak"], name="Birch Lodge")
    assert ids_of(fx.search("birch")) == [ids["door"]]


def test_filters(fx) -> None:
    ids = seed(fx)
    assert ids_of(fx.find_orders("assignee:t1")) == [ids["tap"]]
    assert ids_of(fx.find_orders("assignee:none")) == [ids["door"]]
    assert ids_of(fx.find_orders("priority:high priority:low")) == [ids["tap"], ids["door"]]
    assert ids_of(fx.find_orders("building:b1 category:electrical")) == [ids["lights"]]
    assert ids_of(fx.find_orders("status:new")) == [ids["door"]]
    assert ids_of(fx.find_orders("status:open elm")) == [ids["tap"], ids["lights"]]


def test_filters_follow_changes(fx) -> None:
    ids = seed(fx)
    fx.assign(ids["door"], ids["raj"])
    fx.assign(ids["tap"], ids["raj"])
    assert ids_of(fx.find_orders("assignee:t3")) == [ids["tap"], ids["door"]]
    assert ids_of(fx.find_orders("assignee:t1")) == []
    fx.complete_order(ids["tap"])
    assert ids_of(fx.find_orders("assignee:t3 status:closed")) == [ids["tap"]]


def test_overdue_filter(fx) -> None:
    ids = seed(fx)
    fx.update_order(ids["door"], priority="emergency")  # due four hours after creation
    assert ids_of(fx.find_orders("overdue:yes")) == []
    for _ in range(300):  # five hours of clock readings
        fx.clock()
    assert ids_of(fx.find_orders("overdue:yes")) == [ids["door"]]


def test_list_orders_filters(fx) -> None:
    ids = seed(fx)
    assert ids_of(fx.list_orders(assignee=ids["ann"])) == [ids["lights"]]
    assert ids_of(fx.list_orders(assignee="none")) == [ids["door"]]
    assert ids_of(fx.list_orders(building_id=ids["oak"])) == [ids["door"]]
    assert ids_of(fx.list_orders(status="open", priority="normal")) == [ids["lights"]]


def test_unknown_filters_are_refused(fx) -> None:
    seed(fx)
    with pytest.raises(ValidationError):
        fx.find_orders("colour:red")
    with pytest.raises(ValidationError):
        fx.find_orders("status:lost")


def test_undo_puts_the_indexes_back(fx) -> None:
    ids = seed(fx)
    fx.assign(ids["door"], ids["raj"])
    fx.undo()
    assert ids_of(fx.search("patel")) == []
    assert ids_of(fx.find_orders("assignee:none")) == [ids["door"]]
