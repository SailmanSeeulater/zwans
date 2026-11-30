"""A technician's calendar as an iCalendar feed (RFC 5545), for their phone.

One VEVENT per booked visit that books the technician (alone or with others), by start
time:

    BEGIN:VEVENT
    UID:v12@fixit
    DTSTAMP:20260301T090000Z          (when the visit was booked)
    DTSTART:20260302T090000Z
    DTEND:20260302T100000Z
    SUMMARY:wo4 Leaking tap
    LOCATION:Elm Court\\, 2A
    END:VEVENT

Lines end with CRLF; commas, semicolons and backslashes in text are escaped.
"""

from datetime import timedelta

from fixit.clock import ical_stamp, parse, parse_slot
from fixit.errors import NotFound
from fixit.ids import sort_key


def escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    )


def _location(store, order: dict) -> str:
    building = store.get("buildings", order["building_id"]) or {}
    unit = store.get("units", order["unit_id"]) or {}
    return f"{building.get('name', '')}, {unit.get('label', '')}"


def booked_visits(store, technician_id: str) -> list[dict]:
    visits = [
        row
        for row in store.rows("visits")
        if row["status"] == "booked" and row["technician_ids"][:1] == [technician_id]
    ]
    return sorted(visits, key=lambda row: (row["start"], sort_key(row["id"])))


def feed(fx, technician_id: str) -> str:
    store = fx.store
    technician = store.get("technicians", technician_id)
    if technician is None:
        raise NotFound("technician", technician_id)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//fixit//visits//EN",
        f"X-WR-CALNAME:{escape(technician['name'])}",
    ]
    for visit in booked_visits(store, technician_id):
        order = store.get("orders", visit["order_id"]) or {}
        start = parse_slot(visit["start"])
        end = start + timedelta(minutes=visit["minutes"])
        stamp = parse(visit["created_at"]) if visit.get("created_at") else start
        lines += [
            "BEGIN:VEVENT",
            f"UID:{visit['id']}@fixit",
            f"DTSTAMP:{ical_stamp(stamp)}",
            f"DTSTART:{ical_stamp(start)}",
            f"DTEND:{ical_stamp(end)}",
            f"SUMMARY:{escape(order.get('id', '') + ' ' + order.get('title', ''))}",
            f"LOCATION:{escape(_location(store, order))}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
