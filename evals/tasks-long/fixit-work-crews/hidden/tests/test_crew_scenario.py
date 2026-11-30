"""Random histories of technicians, orders, crew changes, visits, deactivations, undos and
reopening, checked after every step against crew_model.Model."""

import random

import pytest
from crew_model import Model, Refused
from fixit import Fixit
from fixit.clock import TickingClock
from fixit.errors import Conflict, OutsideHours, ValidationError
from fixit.io import ical
from fixit.reports import workload

CATEGORIES = ["plumbing", "electrical", "general"]
DAYS = ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-07"]  # Mon, Tue, Wed, Sat
OPS = ["tech", "order", "set", "add", "remove", "lead", "visit", "done_visit", "complete",
       "deactivate", "undo", "reopen"]
WEIGHTS = [1, 4, 4, 4, 3, 3, 6, 2, 1, 1, 2, 1]


def expect(refused: Refused, call) -> None:
    if refused.either:
        with pytest.raises((ValidationError, Conflict)):
            call()
    elif refused.kind == "validation":
        with pytest.raises(ValidationError):
            call()
    elif refused.kind == "clash-or-hours":
        with pytest.raises(Conflict):
            call()
    else:
        kind = OutsideHours if refused.kind == "hours" else Conflict
        with pytest.raises(kind) as caught:
            call()
        if refused.kind == "clash":
            assert not isinstance(caught.value, OutsideHours)
        assert caught.value.technician_ids == refused.technician_ids


def check(fx: Fixit, model: Model) -> None:
    state = model.state
    for oid, expected in state.orders.items():
        order = fx.order(oid)
        assert order.assignees == expected["crew"], oid
        assert order.assignee == (expected["crew"][0] if expected["crew"] else None), oid
        assert order.status == expected["status"], oid
    for vid, expected in state.visits.items():
        visit = fx.visit(vid)
        assert visit.status == expected["status"], vid
        if expected["status"] != "cancelled":
            assert visit.technician_ids == expected["techs"], vid
    rows = {row.technician_id: row for row in workload.workload(fx)}
    for tid, tech in state.techs.items():
        assert [o.id for o in fx.find_orders(f"assignee:{tid}")] == model.orders_of(tid), tid
        feed = ical.feed(fx, tid)
        uids = [line[4:-6] for line in feed.split("\r\n") if line.startswith("UID:")]
        assert uids == model.feed(tid), tid
        if tech["active"]:
            row = rows[tid]
            got = (row.open_orders, row.leading, row.visits, row.booked_minutes)
            assert got == model.workload(tid), tid
        else:
            assert tid not in rows
    assert [o.id for o in fx.find_orders("assignee:none")] == model.unassigned()


@pytest.mark.parametrize("seed", range(8))
def test_random_crew_histories(seed, tmp_path) -> None:
    rng = random.Random(seed)
    path = tmp_path / "fixit.json"
    clock = TickingClock("2026-03-01T08:00:00Z", step=7)
    fx = Fixit.open(path, clock=clock)
    building = fx.add_building("Elm Court")
    unit = fx.add_unit(building.id, "2A")
    model = Model()

    def add_tech() -> None:
        skills = rng.sample(["plumbing", "electrical"], rng.randint(1, 2))
        hours = rng.random() < 0.5
        tech = fx.add_technician(
            f"Tech {len(model.state.techs) + 1}",
            skills=skills,
            hours="mon-fri 08:00-16:00" if hours else None,
        )
        model.add_tech(tech.id, skills, hours)

    for _ in range(4):
        add_tech()
    model.undo_stack = []  # the model undoes only what the scenario did

    def techs() -> list[str]:
        return list(model.state.techs)

    def an_order() -> str | None:
        return rng.choice(list(model.state.orders)) if model.state.orders else None

    for step in range(60):
        op = rng.choices(OPS, WEIGHTS)[0] if model.state.orders else "order"
        if op == "tech":
            add_tech()
        elif op == "order":
            category = rng.choice(CATEGORIES)
            crew = rng.sample(techs(), rng.randint(0, 3))
            oid = f"wo{len(model.state.orders) + 1}"
            try:
                model.create_order(oid, category, crew)
            except Refused as refused:
                expect(refused, lambda: fx.create_order(unit.id, "Job", category=category,
                                                        assignees=crew))
            else:
                assert fx.create_order(unit.id, f"Job {step}", category=category,
                                       assignees=crew).id == oid
        elif op in ("set", "add", "remove", "lead"):
            oid = an_order()
            current = model.state.orders[oid]["crew"]
            tid = rng.choice(techs())
            if op == "set":
                crew = rng.sample(techs(), rng.randint(0, 3))
                call = lambda: fx.set_crew(oid, crew)  # noqa: E731
            elif op == "add":
                crew = None if tid in current else [*current, tid]
                call = lambda: fx.add_to_crew(oid, tid)  # noqa: E731
            elif op == "remove":
                crew = [t for t in current if t != tid] if tid in current else None
                call = lambda: fx.remove_from_crew(oid, tid)  # noqa: E731
            else:
                crew = [tid, *[t for t in current if t != tid]] if tid in current else None
                call = lambda: fx.set_lead(oid, tid)  # noqa: E731
            try:
                if crew is None:  # already a member, or not one
                    raise Refused("validation")
                model.change_crew(oid, crew)
            except Refused as refused:
                expect(refused, call)
            else:
                assert call().assignees == crew
        elif op == "visit":
            oid = an_order()
            start = f"{rng.choice(DAYS)}T{rng.randint(6, 18):02d}:{rng.choice(['00', '30'])}"
            minutes = rng.choice([30, 60, 90])
            vid = f"v{len(model.state.visits) + 1}"
            try:
                model.book(vid, oid, start, minutes)
            except Refused as refused:
                expect(refused, lambda: fx.schedule_visit(oid, start, minutes))
            else:
                assert fx.schedule_visit(oid, start, minutes).id == vid
        elif op == "done_visit":
            booked = [v for v, visit in model.state.visits.items() if visit["status"] == "booked"]
            if not booked:
                continue
            vid = rng.choice(booked)
            fx.complete_visit(vid)
            model.complete_visit(vid)
        elif op == "complete":
            oid = an_order()
            try:
                model.complete_order(oid)
            except Refused as refused:
                expect(refused, lambda: fx.complete_order(oid))
            else:
                fx.complete_order(oid)
        elif op == "deactivate":
            active = [t for t, tech in model.state.techs.items() if tech["active"]]
            if len(active) <= 2:
                continue
            tid = rng.choice(active)
            fx.deactivate_technician(tid)
            model.deactivate(tid)
        elif op == "undo":
            if not model.undo_stack:
                continue
            fx.undo()
            model.undo()
        elif op == "reopen":
            fx.save()
            fx = Fixit.open(path, clock=clock)
        check(fx, model)
