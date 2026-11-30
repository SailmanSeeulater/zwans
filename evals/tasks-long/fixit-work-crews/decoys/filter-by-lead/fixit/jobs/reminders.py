"""Visit reminders: the evening before, each technician gets one `visit_reminder` notice
per visit that books them on the given day (`fixit jobs remind DAY`): visits in start
order, and for each visit its technicians in crew order. Running it twice sends the
reminders twice."""

from datetime import date

from fixit.models import Notice, Visit
from fixit.services.notices import NoticeService


def _where(store, order: dict) -> str:
    building = store.get("buildings", order["building_id"]) or {}
    unit = store.get("units", order["unit_id"]) or {}
    return f"{building.get('name', '?')}, {unit.get('label', '?')}"


def visits_on(fx, day: date) -> list[Visit]:
    wanted = day.isoformat()
    return [visit for visit in fx.visits(status="booked") if visit.start[:10] == wanted]


def run_reminders(fx, day: date | str) -> list[Notice]:
    if isinstance(day, str):
        day = date.fromisoformat(day)
    notices: NoticeService = fx.notice_service
    sent = []
    for visit in visits_on(fx, day):
        order = fx.store.get("orders", visit.order_id)
        if order is None:
            continue
        text = f"{visit.start[11:]} {order['id']} {order['title']} at {_where(fx.store, order)}"
        for technician_id in visit.technician_ids:
            sent.append(notices.send(technician_id, "visit_reminder", order["id"], text))
    return sent
