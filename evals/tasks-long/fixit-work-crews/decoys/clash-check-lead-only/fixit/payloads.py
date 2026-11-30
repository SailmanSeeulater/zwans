"""The shapes webhook payloads take.

Payloads are part of fixit's public interface: receivers parse them, so a field, once
sent, keeps its name and meaning.
"""

from fixit.models import Technician, Visit, WorkOrder


def order_payload(order: WorkOrder) -> dict:
    return {
        "id": order.id,
        "building_id": order.building_id,
        "unit_id": order.unit_id,
        "title": order.title,
        "category": order.category,
        "priority": order.priority,
        "status": order.status,
        "assignee": order.assignee,
        "assignees": list(order.assignees),
        "vendor_id": order.vendor_id,
        "created_at": order.created_at,
        "due_at": order.due_at,
        "closed_at": order.closed_at,
    }


def visit_payload(visit: Visit) -> dict:
    return {
        "id": visit.id,
        "order_id": visit.order_id,
        "start": visit.start,
        "minutes": visit.minutes,
        "technician_id": visit.technician_id,
        "technician_ids": list(visit.technician_ids),
        "status": visit.status,
        "worked": visit.worked,
    }


def technician_payload(technician: Technician) -> dict:
    return {
        "id": technician.id,
        "name": technician.name,
        "email": technician.email,
        "skills": list(technician.skills),
        "active": technician.active,
    }
