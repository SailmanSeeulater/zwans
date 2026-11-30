"""Small helpers for names and words."""

import re
import unicodedata

_WORD = re.compile(r"[a-z0-9]+")


def fold(text: str) -> str:
    """Lower case without accents: "Zoë" -> "zoe"."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def words(text: str) -> list[str]:
    return _WORD.findall(fold(text))


def clean(text: str | None) -> str:
    return " ".join((text or "").split())


def short(text: str, limit: int = 40) -> str:
    text = clean(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def split_list(cell: str, separator: str = ";") -> list[str]:
    return [part.strip() for part in (cell or "").split(separator) if part.strip()]
