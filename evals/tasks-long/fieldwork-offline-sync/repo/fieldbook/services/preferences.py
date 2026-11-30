"""Preferences of this tablet, kept in the data file's "settings" section.

    default_inspector   who new inspections go to when none is named (an inspector id)
    report_title        the heading of printed inspection reports
    home_region         the region `fieldbook site list` shows when none is asked for

They are not records: changing one is not an undo step and fires no event.
"""

from fieldbook.errors import NotFound, ValidationError
from fieldbook.store import Store

DEFAULTS = {"default_inspector": None, "report_title": "Inspection report", "home_region": None}


class Preferences:
    def __init__(self, store: Store) -> None:
        self.store = store

    def get(self, key: str):
        if key not in DEFAULTS:
            raise ValidationError(f"No setting {key!r}; there are {', '.join(DEFAULTS)}.")
        return self.store.settings.get(key, DEFAULTS[key])

    def set(self, key: str, value) -> None:
        if key not in DEFAULTS:
            raise ValidationError(f"No setting {key!r}; there are {', '.join(DEFAULTS)}.")
        if value in ("", None):
            self.store.settings.pop(key, None)
            return
        value = str(value).strip()
        if key == "default_inspector" and not self.store.has("inspectors", value):
            raise NotFound("inspector", value)
        self.store.settings[key] = value

    def all(self) -> dict:
        return {key: self.get(key) for key in DEFAULTS}
