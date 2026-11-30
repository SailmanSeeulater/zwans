"""Parts used on an order: what, how many and by whom. Counts only; stock lives elsewhere."""

from fixit import ids
from fixit.errors import NotFound, ValidationError
from fixit.models import PartUse, WorkOrder
from fixit.services.base import Service
from fixit.services.orderlog import OrderLog
from fixit.text import clean


class PartService(Service):
    def __init__(self, *args, log: OrderLog) -> None:
        super().__init__(*args)
        self.log = log

    def use(
        self, order_id: str, part: str, quantity: int = 1, technician_id: str | None = None
    ) -> PartUse:
        row = self.store.get("orders", order_id)
        if row is None:
            raise NotFound("order", order_id)
        order = WorkOrder.from_row(row)
        if order.status == "cancelled":
            raise ValidationError(f"Order {order.id} is cancelled.")
        part = clean(part).lower()
        if not part:
            raise ValidationError("Which part?")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
            raise ValidationError(f"{quantity!r} is not a quantity (a whole number from 1).")
        if technician_id is None:
            technician_id = order.assignee
        if technician_id is None:
            raise ValidationError(f"No one is assigned to {order.id}; say who used the part.")
        if not self.store.has("technicians", technician_id):
            raise NotFound("technician", technician_id)
        if technician_id not in order.assignees:
            raise ValidationError(f"{technician_id} is not on the crew of {order.id}.")
        use = PartUse(
            id=ids.next_id(self.store, "parts"),
            order_id=order.id,
            part=part,
            quantity=quantity,
            technician_id=technician_id,
            at=self.clock(),
        )
        self.store.put("parts", use.to_row())
        self.log.add(order.id, "part", f"{quantity} x {part} ({technician_id})")
        return use

    def for_order(self, order_id: str) -> list[PartUse]:
        return [PartUse.from_row(row) for row in self.store.find("parts", order_id=order_id)]

    def all(self) -> list[PartUse]:
        return [PartUse.from_row(row) for row in self.store.rows("parts")]
