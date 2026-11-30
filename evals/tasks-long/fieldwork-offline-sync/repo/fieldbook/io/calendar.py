"""Planned inspections as an iCalendar file, one all-day event each, for the office calendar.

Each event's UID is the inspection id at "fieldbook", so importing the file again updates
the events instead of adding them twice.
"""

from fieldbook.clock import add_days

PRODUCT = "-//fieldbook//inspections//EN"


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    )


def calendar_text(fb, inspector_id: str | None = None) -> str:
    sites = {row["id"]: row for row in fb.store.rows("sites")}
    names = {row["id"]: row["name"] for row in fb.store.rows("templates")}
    stamp = fb.clock().replace("-", "").replace(":", "")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODUCT}"]
    for inspection in fb.inspections(status="planned", inspector_id=inspector_id):
        if not inspection.scheduled:
            continue
        site = sites.get(inspection.site_id, {"name": "?", "address": ""})
        day = inspection.scheduled.replace("-", "")
        next_day = add_days(inspection.scheduled, 1).replace("-", "")
        summary = f"{names.get(inspection.template_id, 'Inspection')} at {site['name']}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{inspection.id}@fieldbook",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{day}",
            f"DTEND;VALUE=DATE:{next_day}",
            f"SUMMARY:{_escape(summary)}",
        ]
        if site.get("address"):
            lines.append(f"LOCATION:{_escape(site['address'])}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
