"""Turning text into index terms."""

from fixit.text import words

STOP = frozenset({"a", "an", "and", "the", "of", "in", "on", "at", "to", "is"})


def terms(*texts: str | None) -> set[str]:
    found: set[str] = set()
    for text in texts:
        if text:
            found.update(word for word in words(text) if word not in STOP)
    return found


def query_terms(text: str) -> list[str]:
    return [word for word in words(text) if word not in STOP]
