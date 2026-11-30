"""Work orders: creating them, assigning crews and moving them through their statuses.

    new -> assigned -> scheduled -> in_progress -> done
                 \\-> on_hold (and back)       any open status -> cancelled

An order is assigned to a crew: technician ids in order, the first being the lead. A crew
that goes from empty to non-empty moves a `new` order to `assigned`; a crew that becomes
empty moves an `assigned` or `scheduled` order back to `new` and cancels its booked
visits. Completing and cancelling also cancel whatever visits are still booked.
"""

from fixit import ids
from fixit.errors import NotFound, ValidationError
from fixit.models import CATEGORIES, PRIORITIES, Technician, WorkOrder
from fixit.payloads import order_payload
from fixit.services import sla
from fixit.services.base import Service
from fixit.services.orderlog import OrderLog
from fixit.services.scheduler import Scheduler
from fixit.services.technicians import TechnicianService
from fixit.text import clean


def no_repeats(technician_ids) -> list[str]:
    crew = list(technician_ids)
    if len(set(crew)) != len(crew):
        raise ValidationError("A crew can't name a technician twice.")
    return crew


class OrderService(Service):
    def __init__(
        self, *args, technicians: TechnicianService, scheduler: Scheduler, log: OrderLog
    ) -> None:
        super().__init__(*args)
        self.technicians = technicians
        self.scheduler = scheduler
        self.log = log

    # -- lookups ----------------------------------------------------------------------

    def get(self, order_id: str) -> WorkOrder:
        row = self.store.get("orders", order_id)
        if row is None:
            raise NotFound("order", order_id)
        return WorkOrder.from_row(row)

    def all(
        self,
        status: str | None = None,
        building_id: str | None = None,
        priority: str | None = None,
        assignee: str | None = None,
    ) -> list[WorkOrder]:
        orders = [WorkOrder.from_row(row) for row in self.store.rows("orders")]
        if status == "open":
            orders = [order for order in orders if order.is_open]
        elif status == "closed":
            orders = [order for order in orders if not order.is_open]
        elif status is not None:
            orders = [order for order in orders if order.status == status]
        if building_id is not None:
            orders = [order for order in orders if order.building_id == building_id]
        if priority is not None:
            orders = [order for order in orders if order.priority == priority]
        if assignee == "none":
            orders = [order for order in orders if not order.assignees]
        elif assignee is not None:
            orders = [order for order in orders if assignee in order.assignees]
        return orders

    # -- helpers ----------------------------------------------------------------------

    def _save(self, order: WorkOrder) -> None:
        order.updated_at = self.clock()
        self.store.put("orders", order.to_row())

    def _about(self, order: WorkOrder) -> list[str]:
        return list(order.assignees)

    def _open(self, order: WorkOrder) -> None:
        if not order.is_open:
            raise ValidationError(f"Order {order.id} is {order.status}.")

    def _qualified(self, technician_id: str, category: str) -> Technician:
        technician = self.technicians.active(technician_id)
        if not technician.can_do(category):
            raise ValidationError(
                f"{technician.name} ({technician.id}) doesn't do {category} work."
            )
        return technician

    def _names(self, crew: list[str]) -> str:
        return ", ".join(self.technicians.get(tid).name for tid in crew)

    # -- creating and changing ------------------------------------------------------------

    def create(
        self,
        unit_id: str,
        title: str,
        category: str = "general",
        priority: str = "normal",
        description: str = "",
        resident_id: str | None = None,
        assignee: str | None = None,
        assignees=None,
    ) -> WorkOrder:
        if assignee is not None and assignees is not None:
            raise ValidationError("Give assignee or assignees, not both.")
        crew = no_repeats(assignees) if assignees is not None else ([assignee] if assignee else [])
        unit = self.store.get("units", unit_id)
        if unit is None:
            raise NotFound("unit", unit_id)
        title = clean(title)
        if not title:
            raise ValidationError("An order needs a title.")
        if category not in CATEGORIES:
            raise ValidationError(f"{category!r} is not a category.")
        if priority not in PRIORITIES:
            raise ValidationError(f"{priority!r} is not a priority.")
        if resident_id is not None and not self.store.has("residents", resident_id):
            raise NotFound("resident", resident_id)
        for technician_id in crew:
            self._qualified(technician_id, category)
        now = self.clock()
        order = WorkOrder(
            id=ids.next_id(self.store, "orders"),
            unit_id=unit_id,
            building_id=unit["building_id"],
            title=title,
            description=(description or "").strip(),
            category=category,
            priority=priority,
            status="assigned" if crew else "new",
            resident_id=resident_id,
            assignees=crew,
            created_at=now,
            updated_at=now,
            due_at=sla.deadline(now, priority, self.settings),
        )
        self.store.put("orders", order.to_row())
        self.log.add(order.id, "created", f"Created: {order.title}")
        if crew:
            self.log.add(order.id, "assigned", f"Crew: {self._names(crew)}")
        self.publish("order.created", {"order": order_payload(order)}, self._about(order))
        return order

    def update(self, order_id: str, **changes) -> WorkOrder:
        order = self.get(order_id)
        changed = []
        if changes.get("title") is not None:
            title = clean(changes["title"])
            if not title:
                raise ValidationError("An order needs a title.")
            if title != order.title:
                order.title = title
                changed.append("title")
        if changes.get("description") is not None:
            description = changes["description"].strip()
            if description != order.description:
                order.description = description
                changed.append("description")
        if changes.get("category") is not None and changes["category"] != order.category:
            category = changes["category"]
            if category not in CATEGORIES:
                raise ValidationError(f"{category!r} is not a category.")
            if order.is_open:
                for technician_id in order.assignees:
                    self._qualified(technician_id, category)
            order.category = category
            changed.append("category")
        if changes.get("priority") is not None and changes["priority"] != order.priority:
            priority = changes["priority"]
            if priority not in PRIORITIES:
                raise ValidationError(f"{priority!r} is not a priority.")
            order.priority = priority
            order.due_at = sla.deadline(order.created_at, priority, self.settings)
            order.warned = False
            changed.append("priority")
        if not changed:
            return order
        self._save(order)
        self.log.add(order.id, "updated", "Changed " + ", ".join(changed))
        self.publish(
            "order.updated", {"order": order_payload(order), "changed": changed}, self._about(order)
        )
        return order

    # -- the crew ---------------------------------------------------------------------

    def set_crew(self, order_id: str, technician_ids) -> WorkOrder:
        order = self.get(order_id)
        self._open(order)
        crew = no_repeats(technician_ids)
        for technician_id in crew:
            if technician_id not in order.assignees:
                self._qualified(technician_id, order.category)
        return self._apply_crew(order, crew)

    def assign(self, order_id: str, technician_id: str) -> WorkOrder:
        return self.set_crew(order_id, [technician_id])

    def unassign(self, order_id: str) -> WorkOrder:
        return self.set_crew(order_id, [])

    def add_to_crew(self, order_id: str, technician_id: str) -> WorkOrder:
        order = self.get(order_id)
        self._open(order)
        if technician_id in order.assignees:
            raise ValidationError(f"{technician_id} is already on the crew of {order.id}.")
        self._qualified(technician_id, order.category)
        return self._apply_crew(order, [*order.assignees, technician_id])

    def remove_from_crew(self, order_id: str, technician_id: str) -> WorkOrder:
        order = self.get(order_id)
        self._open(order)
        if technician_id not in order.assignees:
            raise ValidationError(f"{technician_id} is not on the crew of {order.id}.")
        return self._apply_crew(order, [tid for tid in order.assignees if tid != technician_id])

    def set_lead(self, order_id: str, technician_id: str) -> WorkOrder:
        order = self.get(order_id)
        self._open(order)
        if technician_id not in order.assignees:
            raise ValidationError(f"{technician_id} is not on the crew of {order.id}.")
        rest = [tid for tid in order.assignees if tid != technician_id]
        return self._apply_crew(order, [technician_id, *rest])

    def _apply_crew(self, order: WorkOrder, crew: list[str]) -> WorkOrder:
        if crew == order.assignees:
            return order
        previous = list(order.assignees)
        self.scheduler.check_joining(order.id, previous, crew)
        self.scheduler.follow_crew(order.id, crew)
        order.assignees = list(crew)
        if crew and not previous and order.status == "new":
            order.status = "assigned"
        if not crew and order.status in ("assigned", "scheduled"):
            order.status = "new"
        self._save(order)
        if crew:
            self.log.add(order.id, "assigned", f"Crew: {self._names(crew)}")
        else:
            self.log.add(order.id, "unassigned", "No one assigned")
        self.publish(
            "order.assigned",
            {
                "order": order_payload(order),
                "previous": previous[0] if previous else None,
                "previous_assignees": previous,
            },
            [*crew, *previous],
        )
        return order

    def release_technician(self, technician_id: str) -> list[WorkOrder]:
        """Take a departing technician off the crew of every open order they're on."""
        released = []
        for order in self.all(status="open"):
            if technician_id in order.assignees:
                crew = [tid for tid in order.assignees if tid != technician_id]
                released.append(self._apply_crew(order, crew))
        return released

    def send_to_vendor(self, order_id: str, vendor_id: str) -> WorkOrder:
        order = self.get(order_id)
        self._open(order)
        vendor = self.store.get("vendors", vendor_id)
        if vendor is None:
            raise NotFound("vendor", vendor_id)
        if order.category not in vendor["categories"]:
            raise ValidationError(f"{vendor['name']} doesn't do {order.category} work.")
        order.vendor_id = vendor_id
        order.status = "on_hold"
        self._save(order)
        self.log.add(order.id, "updated", f"Sent to {vendor['name']}")
        self.publish(
            "order.updated",
            {"order": order_payload(order), "changed": ["vendor_id", "status"]},
            self._about(order),
        )
        return order

    # -- statuses ---------------------------------------------------------------------

    def _move(self, order: WorkOrder, status: str) -> WorkOrder:
        before = order.status
        order.status = status
        if status in ("done", "cancelled"):
            order.closed_at = self.clock()
        self._save(order)
        self.log.add(order.id, "status", f"{before} -> {status}")
        self.publish(
            "order.status_changed",
            {"order": order_payload(order), "from": before},
            self._about(order),
        )
        return order

    def start(self, order_id: str) -> WorkOrder:
        order = self.get(order_id)
        self._open(order)
        if not order.assignees:
            raise ValidationError(f"No one is assigned to {order.id}.")
        if order.status == "in_progress":
            return order
        return self._move(order, "in_progress")

    def hold(self, order_id: str) -> WorkOrder:
        order = self.get(order_id)
        self._open(order)
        if order.status == "on_hold":
            return order
        return self._move(order, "on_hold")

    def resume(self, order_id: str) -> WorkOrder:
        order = self.get(order_id)
        if order.status != "on_hold":
            raise ValidationError(f"Order {order.id} is not on hold.")
        if not order.assignees:
            status = "new"
        elif self.scheduler.visits(order.id, status="booked"):
            status = "scheduled"
        else:
            status = "assigned"
        return self._move(order, status)

    def complete(self, order_id: str) -> WorkOrder:
        order = self.get(order_id)
        self._open(order)
        if not order.assignees:
            raise ValidationError(f"No one is assigned to {order.id}.")
        self.scheduler.cancel_order_visits(order.id)
        return self._move(order, "done")

    def cancel(self, order_id: str) -> WorkOrder:
        order = self.get(order_id)
        self._open(order)
        self.scheduler.cancel_order_visits(order.id)
        return self._move(order, "cancelled")

    def add_note(self, order_id: str, text: str, author: str = "") -> None:
        self.get(order_id)
        text = clean(text)
        if not text:
            raise ValidationError("A note needs some text.")
        self.log.add(order_id, "note", f"{author}: {text}" if author else text)
