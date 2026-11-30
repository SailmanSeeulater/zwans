"""Consistency checks on a data file (`fixit check`, and before every restore).

Each problem is one line naming the record and what is wrong with it. An empty list
means the file is consistent.
"""

from fixit.models import OPEN_STATUSES


def check_document(document: dict) -> list[str]:
    tables = document.get("tables", {})
    buildings = tables.get("buildings", {})
    units = tables.get("units", {})
    technicians = tables.get("technicians", {})
    orders = tables.get("orders", {})
    problems = []

    for unit in units.values():
        if unit.get("building_id") not in buildings:
            problems.append(f"unit {unit['id']}: building {unit.get('building_id')} doesn't exist")

    for order in orders.values():
        if order.get("unit_id") not in units:
            problems.append(f"order {order['id']}: unit {order.get('unit_id')} doesn't exist")
        technician_id = order.get("assignee")
        if technician_id is None:
            continue
        technician = technicians.get(technician_id)
        if technician is None:
            problems.append(f"order {order['id']}: technician {technician_id} doesn't exist")
        elif order.get("status") in OPEN_STATUSES and not technician.get("active", True):
            problems.append(f"order {order['id']}: technician {technician_id} is inactive")

    for visit in tables.get("visits", {}).values():
        order = orders.get(visit.get("order_id"))
        if order is None:
            problems.append(f"visit {visit['id']}: order {visit.get('order_id')} doesn't exist")
            continue
        if visit.get("technician_id") not in technicians:
            problems.append(
                f"visit {visit['id']}: technician {visit.get('technician_id')} doesn't exist"
            )
        if visit.get("status") != "booked":
            continue
        if order.get("status") not in OPEN_STATUSES:
            problems.append(f"visit {visit['id']}: booked on {order['status']} order {order['id']}")
        elif visit.get("technician_id") != order.get("assignee"):
            problems.append(
                f"visit {visit['id']}: books {visit.get('technician_id')}, "
                f"who is not assigned to {order['id']}"
            )

    for part in tables.get("parts", {}).values():
        if part.get("order_id") not in orders:
            problems.append(f"part {part['id']}: order {part.get('order_id')} doesn't exist")
    return problems


def check(fx) -> list[str]:
    return check_document(fx.store.document())
