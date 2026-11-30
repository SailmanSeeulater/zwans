"""Visits: booking an order's crew into a time slot.

A visit books every member of the order's crew from `start` for `minutes`. Booking checks
each member, in crew order: first that the slot is inside their working hours, then that
they have no other booked visit overlapping it (back to back is fine). If any member is
outside their hours it raises OutsideHours listing all who are; otherwise, if any has a
clash, Conflict listing all who have one.

A booked visit always books the order's current crew: when the crew changes, the order's
booked visits change with it (see `follow_crew`). Booking a visit moves an `assigned`
order to `scheduled`; cancelling the last booked visit of a `scheduled` order moves it
back to `assigned`; completing a visit moves the order to `in_progress` if it wasn't
there or further along.
"""

from datetime import datetime, timedelta

from fixit import ids
from fixit.clock import format_slot, parse_slot
from fixit.errors import Conflict, NotFound, OutsideHours, ValidationError
from fixit.hours import fits
from fixit.models import Visit, WorkOrder
from fixit.payloads import visit_payload
from fixit.services.base import Service
from fixit.services.orderlog import OrderLog
from fixit.services.technicians import TechnicianService

MAX_MINUTES = 12 * 60


def overlaps(start: datetime, minutes: int, other_start: datetime, other_minutes: int) -> bool:
    end = start + timedelta(minutes=minutes)
    other_end = other_start + timedelta(minutes=other_minutes)
    return start < other_end and other_start < end


def read_slot(start: str, minutes) -> tuple[datetime, int]:
    try:
        moment = parse_slot(start)
    except (ValueError, AttributeError):
        raise ValidationError(f"{start!r} is not a time like 2026-03-02T09:00.") from None
    if isinstance(minutes, bool) or not isinstance(minutes, int):
        raise ValidationError(f"{minutes!r} is not a number of minutes.")
    if not 0 < minutes <= MAX_MINUTES:
        raise ValidationError(f"A visit lasts between 1 and {MAX_MINUTES} minutes.")
    return moment, minutes


class Scheduler(Service):
    def __init__(self, *args, technicians: TechnicianService, log: OrderLog) -> None:
        super().__init__(*args)
        self.technicians = technicians
        self.log = log

    # -- lookups ----------------------------------------------------------------------

    def get(self, visit_id: str) -> Visit:
        row = self.store.get("visits", visit_id)
        if row is None:
            raise NotFound("visit", visit_id)
        return Visit.from_row(row)

    def visits(
        self,
        order_id: str | None = None,
        technician_id: str | None = None,
        status: str | None = None,
    ) -> list[Visit]:
        rows = self.store.rows("visits")
        if order_id is not None:
            rows = [row for row in rows if row["order_id"] == order_id]
        if technician_id is not None:
            rows = [row for row in rows if technician_id in row["technician_ids"]]
        if status is not None:
            rows = [row for row in rows if row["status"] == status]
        visits = [Visit.from_row(row) for row in rows]
        return sorted(visits, key=lambda visit: (visit.start, ids.sort_key(visit.id)))

    def _order(self, order_id: str) -> WorkOrder:
        row = self.store.get("orders", order_id)
        if row is None:
            raise NotFound("order", order_id)
        return WorkOrder.from_row(row)

    # -- checks -----------------------------------------------------------------------

    def clashes(
        self, technician_id: str, start: datetime, minutes: int, exclude=()
    ) -> list[Visit]:
        found = []
        for row in self.store.rows("visits"):
            if row["status"] != "booked" or row["id"] in exclude:
                continue
            if technician_id not in row["technician_ids"]:
                continue
            if overlaps(start, minutes, parse_slot(row["start"]), row["minutes"]):
                found.append(Visit.from_row(row))
        return found

    def check(self, technician_ids, start: datetime, minutes: int, exclude=()) -> None:
        """Raise OutsideHours or Conflict naming every technician who can't make it."""
        technician_ids = list(technician_ids)
        off = [
            tid
            for tid in technician_ids
            if not fits(self.technicians.get(tid).hours, start, minutes)
        ]
        if off:
            raise OutsideHours(
                f"{', '.join(off)} {'doesn' if len(off) == 1 else 'don'}'t work at "
                f"{format_slot(start)} for {minutes} minutes",
                off,
            )
        busy = {tid: self.clashes(tid, start, minutes, exclude) for tid in technician_ids}
        clashing = [tid for tid in technician_ids if busy[tid]]
        if clashing:
            details = ", ".join(f"{tid} ({busy[tid][0].id})" for tid in clashing)
            raise Conflict(f"Already booked at {format_slot(start)}: {details}", clashing)

    # -- changes ----------------------------------------------------------------------

    def book(self, order_id: str, start: str, minutes: int = 60) -> Visit:
        order = self._order(order_id)
        if not order.is_open:
            raise ValidationError(f"Order {order.id} is {order.status}.")
        if not order.assignees:
            raise ValidationError(f"No one is assigned to {order.id}.")
        moment, minutes = read_slot(start, minutes)
        self.check([order.assignee], moment, minutes)
        visit = Visit(
            id=ids.next_id(self.store, "visits"),
            order_id=order.id,
            start=format_slot(moment),
            minutes=minutes,
            technician_ids=list(order.assignees),
            created_at=self.clock(),
        )
        self.store.put("visits", visit.to_row())
        if order.status == "assigned":
            order.status = "scheduled"
            order.updated_at = self.clock()
            self.store.put("orders", order.to_row())
        self.log.add(order.id, "visit", f"Visit {visit.id} booked for {visit.start}")
        self.publish("visit.scheduled", {"visit": visit_payload(visit)}, visit.technician_ids)
        return visit

    def reschedule(self, visit_id: str, start: str, minutes: int | None = None) -> Visit:
        visit = self.get(visit_id)
        if visit.status != "booked":
            raise ValidationError(f"Visit {visit.id} is {visit.status}.")
        moment, minutes = read_slot(start, visit.minutes if minutes is None else minutes)
        self.check(visit.technician_ids, moment, minutes, exclude={visit.id})
        visit.start = format_slot(moment)
        visit.minutes = minutes
        self.store.put("visits", visit.to_row())
        self.log.add(visit.order_id, "visit", f"Visit {visit.id} moved to {visit.start}")
        self.publish("visit.rescheduled", {"visit": visit_payload(visit)}, visit.technician_ids)
        return visit

    def complete(self, visit_id: str, worked: int | None = None) -> Visit:
        visit = self.get(visit_id)
        if visit.status != "booked":
            raise ValidationError(f"Visit {visit.id} is {visit.status}.")
        if worked is not None and (isinstance(worked, bool) or not isinstance(worked, int)):
            raise ValidationError(f"{worked!r} is not a number of minutes.")
        if worked is not None and worked < 0:
            raise ValidationError("Minutes worked can't be negative.")
        visit.status = "done"
        visit.worked = visit.minutes if worked is None else worked
        self.store.put("visits", visit.to_row())
        order = self._order(visit.order_id)
        if order.status in ("new", "assigned", "scheduled"):
            order.status = "in_progress"
            order.updated_at = self.clock()
            self.store.put("orders", order.to_row())
        self.log.add(order.id, "visit", f"Visit {visit.id} done ({visit.worked} min)")
        self.publish("visit.completed", {"visit": visit_payload(visit)}, visit.technician_ids)
        return visit

    def cancel(self, visit_id: str) -> Visit:
        visit = self.get(visit_id)
        if visit.status != "booked":
            raise ValidationError(f"Visit {visit.id} is {visit.status}.")
        visit.status = "cancelled"
        self.store.put("visits", visit.to_row())
        self._after_cancel(visit.order_id)
        self.log.add(visit.order_id, "visit", f"Visit {visit.id} cancelled")
        self.publish("visit.cancelled", {"visit": visit_payload(visit)}, visit.technician_ids)
        return visit

    def _after_cancel(self, order_id: str) -> None:
        order = self._order(order_id)
        if order.status == "scheduled" and not self.visits(order.id, status="booked"):
            order.status = "assigned"
            order.updated_at = self.clock()
            self.store.put("orders", order.to_row())

    # -- following the crew -------------------------------------------------------------

    def check_joining(self, order_id: str, old_crew, new_crew) -> None:
        """Check the members joining a crew against each booked visit of the order."""
        joining = [tid for tid in new_crew if tid not in old_crew]
        if not joining:
            return
        booked = self.visits(order_id, status="booked")
        own = {visit.id for visit in booked}
        for visit in booked:
            self.check(joining, parse_slot(visit.start), visit.minutes, exclude=own)

    def follow_crew(self, order_id: str, crew) -> list[Visit]:
        """Give the order's booked visits its new crew (empty: cancel them, silently)."""
        if not crew:
            return self.cancel_order_visits(order_id)
        booked = self.visits(order_id, status="booked")
        for visit in booked:
            visit.technician_ids = list(crew)
            self.store.put("visits", visit.to_row())
        return booked

    def cancel_order_visits(self, order_id: str) -> list[Visit]:
        """Cancel the order's booked visits along with it (no visit.cancelled events)."""
        booked = self.visits(order_id, status="booked")
        for visit in booked:
            visit.status = "cancelled"
            self.store.put("visits", visit.to_row())
        return booked
