"""Small text helpers: ISBNs, card numbers, folding words for search."""

import re
import unicodedata

_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def clean_isbn(text: str) -> str:
    return re.sub(r"[\s-]", "", text or "").upper()


def isbn_ok(isbn: str) -> bool:
    if re.fullmatch(r"\d{9}[\dX]", isbn):
        total = sum((10 - i) * (10 if ch == "X" else int(ch)) for i, ch in enumerate(isbn))
        return total % 11 == 0
    if re.fullmatch(r"\d{13}", isbn):
        total = sum((1 if i % 2 == 0 else 3) * int(ch) for i, ch in enumerate(isbn))
        return total % 10 == 0
    return False


def clean_card(text: str) -> str:
    return re.sub(r"\s", "", text or "")


def card_ok(card: str) -> bool:
    """Library cards are 6 to 14 digits."""
    return bool(re.fullmatch(r"\d{6,14}", card))


def fold(text: str) -> str:
    """Lower case without accents: "Bronte" matches "Brontë"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def words(text: str) -> list[str]:
    return _WORD.findall(fold(text))


def shorten(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"
