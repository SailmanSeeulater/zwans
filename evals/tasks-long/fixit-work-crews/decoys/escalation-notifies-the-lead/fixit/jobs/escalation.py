"""The deadline job: warnings before an order's deadline and escalations after it.

Run it every few minutes (`fixit jobs escalate`). For each open order that isn't on hold:

- less than `warn_fraction` of its SLA time left, not yet warned: one `due_soon` notice to
  each member of the crew, or to dispatch if the crew is empty;
- past its deadline (level 1): one `overdue` notice to each member of the crew, then one
  to dispatch;
- past its deadline by its SLA time again (level 2): one `escalated` notice to each
  member of the crew, one to dispatch, then one to the building's manager.

Crew members are notified in crew order.

An order that has reached a level gets that level's notices once, and only the highest
level it has reached. Each escalation also sends an `order.escalated` webhook.
"""

from fixit.clock import add_hours
from fixit.events import Event
from fixit.models import Notice, WorkOrder
from fixit.payloads import order_payload
from fixit.services import sla
from fixit.services.notices import DISPATCH, manager_of


def _level(order: WorkOrder, now: str, sla_hours: float) -> int:
    if now <= order.due_at:
        return 0
    if now > add_hours(order.due_at, sla_hours):
        return 2
    return 1


def _technicians(order: WorkOrder) -> list[str]:
    return [order.assignee] if order.assignee else []


def run_escalations(fx, now: str | None = None) -> list[Notice]:
    now = now or fx.clock()
    sent: list[Notice] = []
    notices = fx.notice_service
    with fx.operation("escalations"):
        for order in fx.orders.all(status="open"):
            if order.status == "on_hold":
                continue
            level = _level(order, now, fx.settings.sla_hours[order.priority])
            what = f"{order.id} {order.title}"
            if level > order.escalation_level:
                order.escalation_level = level
                recipients = [*_technicians(order), DISPATCH]
                if level == 2:
                    recipients.append(manager_of(order.building_id))
                kind = "overdue" if level == 1 else "escalated"
                text = f"{what} is overdue (due {order.due_at})"
                if level == 2:
                    text = f"{what} is still not done (due {order.due_at})"
                for to in recipients:
                    sent.append(notices.send(to, kind, order.id, text))
                fx.store.put("orders", order.to_row())
                fx.bus.publish(
                    Event(
                        "order.escalated",
                        {"order": order_payload(order), "level": level},
                        tuple(_technicians(order)),
                    )
                )
            elif level == 0 and not order.warned and sla.due_soon(order, now, fx.settings):
                order.warned = True
                for to in _technicians(order) or [DISPATCH]:
                    sent.append(notices.send(to, "due_soon", order.id, f"{what} is due {order.due_at}"))
                fx.store.put("orders", order.to_row())
    return sent
