"""Small text helpers: names, words, e-mail addresses, phone numbers, tags."""

import re
import unicodedata

_WORD = re.compile(r"[\w']+")
_TAG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def fold(text: str) -> str:
    """Lower case without accents: "Zoë" -> "zoe"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def words(text: str) -> list[str]:
    return [word.strip("'") for word in _WORD.findall(fold(text)) if word.strip("'")]


def digits(text: str) -> str:
    return "".join(c for c in text if c.isdigit())


def clean_name(name: str) -> str:
    return " ".join(name.split())


def is_email(text: str) -> bool:
    return bool(_EMAIL.match(text))


def same_email(first: str, second: str) -> bool:
    return first.strip().casefold() == second.strip().casefold()


def normalize_tag(tag: str) -> str:
    return tag.strip().lower()


def is_tag(tag: str) -> bool:
    return bool(_TAG.match(tag))


def shorten(text: str, width: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1].rstrip() + "…"


def split_cell(cell: str) -> list[str]:
    """A CSV cell holding several values separated by ";"."""
    return [part.strip() for part in cell.split(";") if part.strip()]
