"""Deadlines.

Every order gets a deadline when it's created: its creation time plus the SLA hours for
its priority (fixit.toml can change them). Changing the priority moves the deadline,
still counted from the creation time. An order is met when it's done by its deadline.
"""

from fixit.clock import add_hours, hours_between
from fixit.config import Settings
from fixit.models import WorkOrder


def deadline(created_at: str, priority: str, settings: Settings) -> str:
    return add_hours(created_at, settings.sla_hours[priority])


def is_overdue(order: WorkOrder, now: str) -> bool:
    return order.is_open and now > order.due_at


def hours_left(order: WorkOrder, now: str) -> float:
    return hours_between(now, order.due_at)


def due_soon(order: WorkOrder, now: str, settings: Settings) -> bool:
    """Open, not yet overdue, and less than `warn_fraction` of its SLA time left."""
    if not order.is_open or now > order.due_at:
        return False
    total = settings.sla_hours[order.priority]
    return hours_left(order, now) < total * settings.warn_fraction


def met(order: WorkOrder) -> bool | None:
    """True or False for a done order, None for any other."""
    if order.status != "done" or order.closed_at is None:
        return None
    return order.closed_at <= order.due_at
