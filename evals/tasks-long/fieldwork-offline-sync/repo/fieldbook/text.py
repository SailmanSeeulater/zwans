"""Small text helpers: normalising for search, tags, CSV cells."""

import re
import unicodedata

TAG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def fold(text: str) -> str:
    """Lower case without accents, for comparing and searching."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


def clean_tag(tag: str) -> str:
    cleaned = str(tag).strip().lower()
    if not TAG.match(cleaned):
        raise ValueError(f"{tag!r} is not a tag (lower case letters, digits and dashes)")
    return cleaned


def clean_tags(tags) -> list[str]:
    """Tags as a sorted list without repeats."""
    if tags is None:
        return []
    if isinstance(tags, str):
        tags = split_cell(tags)
    return sorted({clean_tag(tag) for tag in tags if str(tag).strip()})


def split_cell(cell: str | None) -> list[str]:
    """A CSV cell holding several values separated by ';'."""
    if not cell:
        return []
    return [part.strip() for part in cell.split(";") if part.strip()]


def join_cell(values) -> str:
    return ";".join(values)


def shorten(text: str, width: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def require(value, what: str) -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        raise ValueError(f"{what} is required")
    return text
