"""Messages in the reader's language.

Every piece of text shelfwise shows people comes from a catalogue in `locales/`, one JSON
file per language, keyed by message id. A plain entry is a template; a plural entry maps
plural categories ("one", "few", "many", "other") to templates, and the `count`
parameter picks one. Templates use `{name}` placeholders. Dates are written with the
language's `format.date` pattern; other values as `str()` gives them.

A key missing from a catalogue falls back to the English entry; a plural entry without
the category asked for falls back to its "other" form.
"""

import json
from datetime import date
from functools import cache
from pathlib import Path

LANGUAGES = ("en", "de", "pl", "fr")
FALLBACK = "en"
LOCALES = Path(__file__).parent / "locales"


@cache
def catalogue(language: str) -> dict:
    return json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))


def check_language(code: str) -> str:
    """The code if shelfwise speaks it, else InvalidValue."""
    if code not in LANGUAGES:
        from shelfwise.errors import InvalidValue

        raise InvalidValue("error.bad_language", code=code)
    return code


def plural_category(language: str, count: int) -> str:
    n = abs(int(count))
    if language == "fr":
        return "one" if n in (0, 1) else "other"
    if language == "pl":
        if n == 1:
            return "one"
        if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
            return "few"
        return "many"
    return "one" if n == 1 else "other"


def format_date(language: str, day: date) -> str:
    return day.strftime(_entry(language, "format.date")[1])


def _entry(language: str, key: str) -> tuple[str, object]:
    """(the language the entry came from, the entry)."""
    entries = catalogue(language)
    if key in entries:
        return language, entries[key]
    return FALLBACK, catalogue(FALLBACK)[key]


def _show(language: str, value) -> str:
    if isinstance(value, date):
        return format_date(language, value)
    return str(value)


def message(language: str, key: str, /, **params) -> str:
    source, entry = _entry(language, key)
    if isinstance(entry, dict):
        category = plural_category(source, params["count"])
        template = entry.get(category, entry["other"])
    else:
        template = entry
    shown = {name: _show(language, value) for name, value in params.items()}
    return template.format(**shown)


CURRENT: str | None = None


class Translator:
    """Messages and dates in one language: `t = Translator("de"); t("checkout.done", ...)`."""

    def __init__(self, language: str = FALLBACK) -> None:
        self.language = check_language(language)

    def __call__(self, key: str, /, **params) -> str:
        return message(self.language, key, **params)

    def date(self, day: date | None) -> str:
        return format_date(self.language, day) if day is not None else ""

    def error(self, exc: Exception) -> str:
        text = getattr(exc, "text", None)
        return text(self.language) if callable(text) else str(exc)
