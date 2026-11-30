"""A small reference model of crews, visits and statuses for the scenario tests.

It knows only what the README's "Work crews" section says: crews in order, every member
qualified and active, visits booking the whole crew and following it, the hours check
before the clash check, statuses moving between empty and non-empty crews, deactivation,
and undo.
"""

import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta

OPEN = ("new", "assigned", "scheduled", "in_progress", "on_hold")
UNDO_LIMIT = 50


def slot(start: str) -> datetime:
    return datetime.strptime(start, "%Y-%m-%dT%H:%M")


def fits(hours: bool, start: str, minutes: int) -> bool:
    """`hours` True means Mon-Fri 08:00-16:00; False means any time."""
    if not hours:
        return True
    moment = slot(start)
    if moment.weekday() >= 5:
        return False
    begin = moment.hour * 60 + moment.minute
    return begin >= 8 * 60 and begin + minutes <= 16 * 60


def overlaps(a_start: str, a_minutes: int, b_start: str, b_minutes: int) -> bool:
    a, b = slot(a_start), slot(b_start)
    return a < b + timedelta(minutes=b_minutes) and b < a + timedelta(minutes=a_minutes)


@dataclass
class State:
    techs: dict[str, dict] = field(default_factory=dict)  # id -> skills, hours, active
    orders: dict[str, dict] = field(default_factory=dict)  # id -> category, status, crew
    visits: dict[str, dict] = field(default_factory=dict)  # id -> order, start, minutes...


class Refused(Exception):
    """What the model expects the app to raise: kind is "validation", "hours" or "clash"."""

    def __init__(self, kind: str, technician_ids=(), either: bool = False) -> None:
        super().__init__(kind)
        self.kind = kind
        self.technician_ids = list(technician_ids)
        self.either = either  # a validation problem and a clash at once: either may come


class Model:
    def __init__(self) -> None:
        self.state = State()
        self.undo_stack: list[State] = []

    # -- bookkeeping ------------------------------------------------------------------

    def _push(self) -> None:
        self.undo_stack.append(copy.deepcopy(self.state))
        del self.undo_stack[:-UNDO_LIMIT]

    def undo(self) -> None:
        self.state = self.undo_stack.pop()

    def qualified(self, tid: str, category: str) -> bool:
        tech = self.state.techs[tid]
        return tech["active"] and (category == "general" or category in tech["skills"])

    def booked(self, order_id: str) -> list[str]:
        found = [
            vid
            for vid, visit in self.state.visits.items()
            if visit["order"] == order_id and visit["status"] == "booked"
        ]
        return sorted(found, key=lambda vid: (self.state.visits[vid]["start"], int(vid[1:])))

    def clashes(self, tid: str, start: str, minutes: int, exclude=()) -> bool:
        return any(
            visit["status"] == "booked"
            and vid not in exclude
            and tid in visit["techs"]
            and overlaps(start, minutes, visit["start"], visit["minutes"])
            for vid, visit in self.state.visits.items()
        )

    def check(self, techs: list[str], start: str, minutes: int, exclude=()) -> Refused | None:
        off = [t for t in techs if not fits(self.state.techs[t]["hours"], start, minutes)]
        if off:
            return Refused("hours", off)
        busy = [t for t in techs if self.clashes(t, start, minutes, exclude)]
        if busy:
            return Refused("clash", busy)
        return None

    # -- technicians ------------------------------------------------------------------

    def add_tech(self, tid: str, skills: list[str], hours: bool) -> None:
        self._push()
        self.state.techs[tid] = {"skills": set(skills), "hours": hours, "active": True}

    def deactivate(self, tid: str) -> None:
        self._push()
        for oid in sorted(self.state.orders, key=lambda key: int(key[2:])):
            order = self.state.orders[oid]
            if order["status"] in OPEN and tid in order["crew"]:
                self._apply(oid, [t for t in order["crew"] if t != tid])
        self.state.techs[tid]["active"] = False

    # -- orders -----------------------------------------------------------------------

    def create_order(self, oid: str, category: str, crew: list[str]) -> None:
        if any(not self.qualified(t, category) for t in crew):
            raise Refused("validation")
        self._push()
        self.state.orders[oid] = {
            "category": category,
            "status": "assigned" if crew else "new",
            "crew": list(crew),
        }

    def change_crew(self, oid: str, crew: list[str]) -> bool:
        """Raise Refused, or apply the crew and say whether anything changed."""
        order = self.state.orders[oid]
        if order["status"] not in OPEN:
            raise Refused("validation")
        joining = [t for t in crew if t not in order["crew"]]
        invalid = any(not self.qualified(t, order["category"]) for t in joining)
        clash = None
        if joining:
            own = set(self.booked(oid))
            for vid in self.booked(oid):
                visit = self.state.visits[vid]
                clash = self.check(joining, visit["start"], visit["minutes"], exclude=own)
                if clash:
                    break
            if clash and len(own) > 1:
                clash = Refused("clash-or-hours")  # which visit's error comes is open
        if invalid and clash:
            raise Refused("validation", either=True)
        if invalid:
            raise Refused("validation")
        if clash:
            raise clash
        if crew == order["crew"]:
            return False
        self._push()
        self._apply(oid, crew)
        return True

    def _apply(self, oid: str, crew: list[str]) -> None:
        order = self.state.orders[oid]
        previous = order["crew"]
        order["crew"] = list(crew)
        if crew and not previous and order["status"] == "new":
            order["status"] = "assigned"
        for vid in self.booked(oid):
            if crew:
                self.state.visits[vid]["techs"] = list(crew)
            else:
                self.state.visits[vid]["status"] = "cancelled"
        if not crew and order["status"] in ("assigned", "scheduled"):
            order["status"] = "new"

    def complete_order(self, oid: str) -> None:
        order = self.state.orders[oid]
        if order["status"] not in OPEN or not order["crew"]:
            raise Refused("validation")
        self._push()
        for vid in self.booked(oid):
            self.state.visits[vid]["status"] = "cancelled"
        order["status"] = "done"

    # -- visits -----------------------------------------------------------------------

    def book(self, vid: str, oid: str, start: str, minutes: int) -> None:
        order = self.state.orders[oid]
        if order["status"] not in OPEN or not order["crew"]:
            raise Refused("validation")
        problem = self.check(order["crew"], start, minutes)
        if problem:
            raise problem
        self._push()
        self.state.visits[vid] = {
            "order": oid,
            "start": start,
            "minutes": minutes,
            "techs": list(order["crew"]),
            "status": "booked",
        }
        if order["status"] == "assigned":
            order["status"] = "scheduled"

    def complete_visit(self, vid: str) -> None:
        self._push()
        visit = self.state.visits[vid]
        visit["status"] = "done"
        order = self.state.orders[visit["order"]]
        if order["status"] in ("new", "assigned", "scheduled"):
            order["status"] = "in_progress"

    # -- what the reports and lookups should say ----------------------------------------

    def orders_of(self, tid: str) -> list[str]:
        return [oid for oid, order in self.state.orders.items() if tid in order["crew"]]

    def unassigned(self) -> list[str]:
        return [oid for oid, order in self.state.orders.items() if not order["crew"]]

    def workload(self, tid: str) -> tuple[int, int, int, int]:
        open_orders = [o for o in self.state.orders.values() if o["status"] in OPEN]
        visits = [
            v for v in self.state.visits.values() if v["status"] != "cancelled" and tid in v["techs"]
        ]
        return (
            sum(tid in order["crew"] for order in open_orders),
            sum(order["crew"][:1] == [tid] for order in open_orders),
            len(visits),
            sum(visit["minutes"] for visit in visits),
        )

    def feed(self, tid: str) -> list[str]:
        booked = [
            vid
            for vid, visit in self.state.visits.items()
            if visit["status"] == "booked" and tid in visit["techs"]
        ]
        return sorted(booked, key=lambda vid: (self.state.visits[vid]["start"], int(vid[1:])))
