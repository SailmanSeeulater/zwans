"""Formatting for the command line."""

import json
import sys

from fixit.hours import describe
from fixit.models import Technician, Visit, WorkOrder
from fixit.payloads import order_payload


def say(*lines: str) -> None:
    for line in lines:
        print(line, file=sys.stdout)


def emit_json(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True))


def order_json(order: WorkOrder) -> dict:
    return {
        **order_payload(order),
        "description": order.description,
        "resident_id": order.resident_id,
    }


def assignee_text(order: WorkOrder) -> str:
    return order.assignee or "-"


def order_line(order: WorkOrder) -> str:
    return (
        f"{order.id:<6} {order.status:<11} {order.priority:<9} "
        f"{assignee_text(order):<8} {order.title}"
    )


def technician_label(fx, technician_id: str) -> str:
    technician = fx.store.get("technicians", technician_id)
    name = technician["name"] if technician else "?"
    return f"{name} ({technician_id})"


def assignee_line(fx, order: WorkOrder) -> str:
    if order.assignee is None:
        return "Assignee: -"
    return f"Assignee: {technician_label(fx, order.assignee)}"


def order_card(fx, order: WorkOrder) -> list[str]:
    lines = [
        f"{order.id}  {order.title}  [{order.status}]",
        f"  {fx.buildings.where(order.unit_id)}",
        f"  {order.category}, {order.priority} priority, due {order.due_at}",
        f"  {assignee_line(fx, order)}",
    ]
    if order.resident_id:
        resident = fx.resident(order.resident_id)
        lines.append(f"  Resident: {resident.name}")
    if order.vendor_id:
        lines.append(f"  Vendor: {fx.vendor(order.vendor_id).name}")
    if order.description:
        lines.append(f"  {order.description}")
    return lines


def technician_line(technician: Technician) -> str:
    flags = "" if technician.active else "  (inactive)"
    skills = ", ".join(technician.skills) or "-"
    return f"{technician.id:<5} {technician.name:<24} {skills}{flags}"


def technician_card(technician: Technician) -> list[str]:
    lines = [f"{technician.name}  [{technician.id}]"]
    if technician.email:
        lines.append(f"  email   {technician.email}")
    if technician.phone:
        lines.append(f"  phone   {technician.phone}")
    lines.append(f"  skills  {', '.join(technician.skills) or '-'}")
    lines.append(f"  hours   {describe(technician.hours)}")
    if not technician.active:
        lines.append("  inactive")
    return lines


def visit_line(visit: Visit) -> str:
    return (
        f"{visit.id:<5} {visit.start}  {visit.minutes:>4} min  {visit.status:<9} "
        f"{visit.order_id:<6} {visit.technician_id}"
    )
