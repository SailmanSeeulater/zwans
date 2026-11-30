"""Small text helpers shared by the index, the CLI and the reports."""

import re
import unicodedata

_WORD = re.compile(r"[a-z0-9]+")


def fold(text: str) -> str:
    """Lower case, accents removed: "Ünïcode" -> "unicode"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def words(text: str) -> list[str]:
    return _WORD.findall(fold(text))


def plural(count: int, word: str, many: str | None = None) -> str:
    """plural(1, "issue") -> "1 issue"; plural(3, "issue") -> "3 issues"."""
    return f"{count} {word if count == 1 else (many or word + 's')}"


def truncate(text: str, width: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def join_names(names: list[str]) -> str:
    return ", ".join(names) if names else "-"


def clean_label(label: str) -> str:
    label = label.strip().lower().replace(" ", "-")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", label):
        raise ValueError(label)
    return label
