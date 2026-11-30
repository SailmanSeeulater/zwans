"""Column names in order CSV files.

The importer accepts the names people actually use in the spreadsheets they send us; the
exporter writes the first name of each.
"""

from fixit.errors import ImportProblem

ALIASES = {
    "id": ("id", "order", "order_id"),
    "unit": ("unit", "unit_id"),
    "title": ("title", "summary", "subject"),
    "description": ("description", "details", "notes"),
    "category": ("category", "trade"),
    "priority": ("priority", "urgency"),
    "resident": ("resident", "resident_id"),
    "assignee": ("assignee", "technician", "assigned_to", "tech"),
    "assignees": ("assignees", "crew"),
}


def normalise(header: str) -> str:
    return header.strip().lower().replace(" ", "_").replace("-", "_")


def map_header(header: list[str]) -> dict[str, int]:
    """Field name -> column position. Unknown columns are ignored; repeats are an error."""
    lookup = {alias: field for field, names in ALIASES.items() for alias in names}
    found: dict[str, int] = {}
    for position, name in enumerate(header):
        field = lookup.get(normalise(name))
        if field is None:
            continue
        if field in found:
            raise ImportProblem(1, f"two columns mean {field!r}")
        found[field] = position
    return found
